#include "NetworkResolver.h"

#include "GioCompat.h"

#include <QDebug>
#include <QDir>
#include <QUrl>
#include <unistd.h>

namespace {
QString findGvfsFusePath(GMount *mount) {
  if (!mount) return QString();
  GFile *root = g_mount_get_root(mount);
  if (!root) return QString();
  char *path = g_file_get_path(root);
  if (path) {
    QString p = QString::fromUtf8(path);
    g_free(path);
    g_object_unref(root);
    return p;
  }
  char *uri = g_file_get_uri(root);
  QString rootUri = uri ? QString::fromUtf8(uri) : QString();
  if (uri) g_free(uri);
  g_object_unref(root);

  QUrl parsed(rootUri);
  QString host = parsed.host();
  QString scheme = parsed.scheme();

  const QString runtime = qEnvironmentVariable(
      "XDG_RUNTIME_DIR",
      QStringLiteral("/run/user/%1").arg(::getuid()));
  QDir gvfs(runtime + QStringLiteral("/gvfs"));
  if (!gvfs.exists()) return QString();

  const auto dirs = gvfs.entryInfoList(QDir::Dirs | QDir::NoDotAndDotDot);
  for (const QFileInfo &fi : dirs) {
    const QString name = fi.fileName();
    if (!scheme.isEmpty() && !name.startsWith(scheme) && !name.startsWith(scheme + QLatin1String("-share"))) {
      continue;
    }
    if (!host.isEmpty() && (name.contains(QLatin1String("host=") + host) || name.contains(QLatin1String("server=") + host))) {
      return fi.absoluteFilePath();
    }
  }
  for (const QFileInfo &fi : dirs) {
    if (!scheme.isEmpty() && (fi.fileName().startsWith(scheme) || fi.fileName().startsWith(scheme + QLatin1String("-share")))) {
      return fi.absoluteFilePath();
    }
  }
  return QString();
}
} // namespace

class NetworkResolver::Private {
public:
  NetworkResolver *q;
  GMountOperation *currentOp = nullptr;
  GMountOperation *pendingOp = nullptr; // kept alive until onMountDone
  QString currentDefaultDomain;
  QString currentUsername;
  GAskPasswordFlags currentFlags = static_cast<GAskPasswordFlags>(0);
  bool wasCancelled = false;

  static void onAskPassword(GMountOperation *op, const gchar *message, const gchar *defaultUser, const gchar *defaultDomain, GAskPasswordFlags flags, gpointer userData) {
    auto *self = static_cast<NetworkResolver::Private *>(userData);
    // CRITICAL: Stop signal emission so GMountOperation's default class handler
    // does not schedule an idle reply with G_MOUNT_OPERATION_UNHANDLED, which would
    // immediately cancel the mount before the user can provide credentials.
    g_signal_stop_emission_by_name(op, "ask-password");

    self->currentOp = op; // Store the active operation waiting for credentials
    self->currentDefaultDomain = defaultDomain ? QString::fromUtf8(defaultDomain) : QString();
    self->currentFlags = flags;
    bool anonymousSupported = (flags & G_ASK_PASSWORD_ANONYMOUS_SUPPORTED) != 0;

    QString user = defaultUser ? QString::fromUtf8(defaultUser) : QString();
    if (user.isEmpty() && !self->currentUsername.isEmpty()) {
      user = self->currentUsername;
    }

    emit self->q->authRequested(
        QString::fromUtf8(message),
        user,
        self->currentDefaultDomain,
        anonymousSupported);
  }

  // Handle SSH host key verification (and other yes/no questions from GIO).
  // Auto-accept: the user explicitly asked to connect to this server.
  static void onAskQuestion(GMountOperation *op, const gchar *message, const gchar **choices, gpointer userData) {
    Q_UNUSED(message) Q_UNUSED(choices) Q_UNUSED(userData)
    g_signal_stop_emission_by_name(op, "ask-question");
    g_mount_operation_set_choice(op, 0);
    g_mount_operation_reply(op, G_MOUNT_OPERATION_HANDLED);
  }

  static void onMountDone(GObject *source, GAsyncResult *res, gpointer userData) {
    auto *self = static_cast<NetworkResolver::Private *>(userData);
    GError *error = nullptr;
    gboolean success = g_file_mount_enclosing_volume_finish(G_FILE(source), res, &error);

    QString localPath;
    QString homePath;
    if (success) {
      GMount *mount = g_file_find_enclosing_mount(G_FILE(source), nullptr, nullptr);
      if (mount) {
        localPath = findGvfsFusePath(mount);
        GFile *root = g_mount_get_root(mount);
        GFile *def = static_cast<GFile *>(g_mount_get_default_location(mount));
        if (root && def) {
          char *rel = g_file_get_relative_path(root, def);
          if (rel && *rel) {
            homePath = !localPath.isEmpty() ? (localPath + QLatin1Char('/') + QString::fromUtf8(rel)) : QString::fromUtf8(rel);
            g_free(rel);
          } else {
            homePath = localPath;
          }
          g_object_unref(def);
        } else if (def) {
          g_object_unref(def);
          homePath = localPath;
        } else {
          homePath = localPath;
        }
        if (root) g_object_unref(root);
        g_object_unref(mount);
      }
    }

    QString errorMsg = error ? QString::fromUtf8(error->message) : QString();
    if (error) g_error_free(error);

    self->wasCancelled = false;
    self->currentOp = nullptr;
    if (self->pendingOp) { g_object_unref(self->pendingOp); self->pendingOp = nullptr; }
    emit self->q->mountFinished(success, errorMsg, localPath, homePath);
    
    // Clean up
    g_object_unref(source);
  }

  static void onUnmountDone(GObject *source, GAsyncResult *res, gpointer userData) {
    auto *self = static_cast<NetworkResolver::Private *>(userData);
    GError *error = nullptr;
    gboolean success = g_mount_unmount_with_operation_finish(G_MOUNT(source), res, &error);
    
    QString errorMsg = error ? QString::fromUtf8(error->message) : QString();
    if (error) g_error_free(error);

    emit self->q->disconnectFinished(success, errorMsg);
    g_object_unref(source);
  }
};

NetworkResolver::NetworkResolver(QObject *parent) : QObject(parent), d(new Private{this}) {}

NetworkResolver::~NetworkResolver() {
  delete d;
}

void NetworkResolver::mountUrl(const QString &url) {
  QString raw = url.trimmed();
  if (raw.isEmpty()) return;

  raw.replace(QLatin1Char('\\'), QLatin1Char('/'));

  if (!raw.contains(QLatin1String("://"))) {
    if (raw.startsWith(QLatin1String("//"))) {
      raw = QStringLiteral("smb:") + raw;
    } else {
      raw = QStringLiteral("smb://") + raw;
    }
  }

  QUrl parsed(raw);
  if (parsed.scheme() == QLatin1String("ssh")) {
    parsed.setScheme(QStringLiteral("sftp"));
  }

  GMountOperation *op = g_mount_operation_new();

  // If credentials were provided in the URI, extract them to pre-set on GMountOperation
  QString initialUser = parsed.userName();
  QString initialPass = parsed.password();
  QString initialDomain;

  if (!initialUser.isEmpty()) {
    if (initialUser.contains(QLatin1Char('\\'))) {
      initialDomain = initialUser.section(QLatin1Char('\\'), 0, 0);
      initialUser = initialUser.section(QLatin1Char('\\'), 1);
    } else if (initialUser.contains(QLatin1Char(';'))) {
      initialDomain = initialUser.section(QLatin1Char(';'), 0, 0);
      initialUser = initialUser.section(QLatin1Char(';'), 1);
    }
    g_mount_operation_set_username(op, initialUser.toUtf8().constData());
    if (!initialDomain.isEmpty()) {
      g_mount_operation_set_domain(op, initialDomain.toUtf8().constData());
    }
  }
  if (!initialPass.isEmpty()) {
    g_mount_operation_set_password(op, initialPass.toUtf8().constData());
  }

  // Strip password from the URI so GVfs backends don't fail immediately on URI credentials
  QUrl cleanUri = parsed;
  if (!initialPass.isEmpty()) {
    cleanUri.setPassword(QString());
  }

  d->currentUsername = initialUser;

  GFile *file = g_file_new_for_uri(cleanUri.toString().toUtf8().constData());
  
  g_signal_connect(op, "ask-password", G_CALLBACK(Private::onAskPassword), d);
  g_signal_connect(op, "ask-question", G_CALLBACK(Private::onAskQuestion), d);

  if (d->pendingOp) {
    g_object_unref(d->pendingOp);
  }
  d->pendingOp = op;
  g_file_mount_enclosing_volume(file, G_MOUNT_MOUNT_NONE, op, nullptr, Private::onMountDone, d);
}

void NetworkResolver::submitAuth(const QString &username, const QString &password, bool rememberSession) {
  submitAuth(username, password, QString(), false, rememberSession);
}

void NetworkResolver::submitAuth(const QString &username, const QString &password, const QString &domain, bool anonymous, bool rememberSession) {
  if (!d->currentOp) return;
  
  if (anonymous) {
    g_mount_operation_set_anonymous(d->currentOp, TRUE);
  } else {
    g_mount_operation_set_anonymous(d->currentOp, FALSE);

    QString u = username.trimmed();
    QString dName = domain.trimmed();

    if (dName.isEmpty()) {
      if (u.contains(QLatin1Char('\\'))) {
        dName = u.section(QLatin1Char('\\'), 0, 0);
        u = u.section(QLatin1Char('\\'), 1);
      } else if (u.contains(QLatin1Char(';'))) {
        dName = u.section(QLatin1Char(';'), 0, 0);
        u = u.section(QLatin1Char(';'), 1);
      } else if (!d->currentDefaultDomain.isEmpty()) {
        dName = d->currentDefaultDomain;
      }
    }

    d->currentUsername = u;
    g_mount_operation_set_username(d->currentOp, u.toUtf8().constData());
    g_mount_operation_set_password(d->currentOp, password.toUtf8().constData());
    if (!dName.isEmpty()) {
      g_mount_operation_set_domain(d->currentOp, dName.toUtf8().constData());
    }
  }

  g_mount_operation_set_password_save(d->currentOp, rememberSession ? G_PASSWORD_SAVE_FOR_SESSION : G_PASSWORD_SAVE_NEVER);
  
  g_mount_operation_reply(d->currentOp, G_MOUNT_OPERATION_HANDLED);
  d->currentOp = nullptr;
}

void NetworkResolver::cancelAuth() {
  if (!d->currentOp) return;
  
  d->wasCancelled = true;
  g_mount_operation_reply(d->currentOp, G_MOUNT_OPERATION_ABORTED);
  d->currentOp = nullptr;
}

void NetworkResolver::disconnectMount(const QString &url) {
  GFile *file = g_file_new_for_uri(url.toUtf8().constData());
  GError *error = nullptr;
  GMount *mount = g_file_find_enclosing_mount(file, nullptr, &error);
  
  if (!mount) {
    if (error) { g_error_free(error); error = nullptr; }
    GVolumeMonitor *mon = g_volume_monitor_get();
    GList *mounts = g_volume_monitor_get_mounts(mon);
    for (GList *l = mounts; l != nullptr; l = l->next) {
      GMount *m = static_cast<GMount *>(l->data);
      GFile *root = g_mount_get_root(m);
      if (root) {
        char *rootUri = g_file_get_uri(root);
        char *rootPath = g_file_get_path(root);
        if ((rootUri && url == QString::fromUtf8(rootUri)) ||
            (rootPath && url == QString::fromUtf8(rootPath))) {
          mount = static_cast<GMount *>(g_object_ref(m));
        }
        if (rootUri) g_free(rootUri);
        if (rootPath) g_free(rootPath);
      }
      if (mount) break;
    }
    g_list_free_full(mounts, g_object_unref);
    g_object_unref(mon);
  }

  if (mount) {
    g_mount_unmount_with_operation(mount, G_MOUNT_UNMOUNT_NONE, nullptr, nullptr, Private::onUnmountDone, d);
  } else {
    QString errorMsg = error ? QString::fromUtf8(error->message) : QStringLiteral("Not mounted");
    if (error) g_error_free(error);
    emit disconnectFinished(false, errorMsg);
  }
  
  g_object_unref(file);
}
