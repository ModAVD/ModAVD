#include <QCoreApplication>
#include <QEventLoop>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QProcess>
#include <QTemporaryDir>
#include <cstdio>
#include <cstdlib>
#ifdef _WIN32
#include <windows.h>
#endif

#include "android/skin/qt/modavd-keymap-save.h"

namespace {
void require(bool condition, const char* message) {
    if (!condition) {
        std::fprintf(stderr, "%s\n", message);
        std::exit(1);
    }
}

QByteArray readBytes(const QString& path) {
    QFile file(path);
    require(file.open(QIODevice::ReadOnly), "Could not open snapshot");
    return file.readAll();
}
}  // namespace

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    require(argc == 2 && QFile::exists(QString::fromLocal8Bit(argv[1])), "Pass a real ModAVD CLI");
    QTemporaryDir dir;
    require(dir.isValid(), "Could not create test directory");
    qunsetenv("MODAVD_KEYMAP_ROOT");
    qunsetenv("MODAVD_KEYMAP_INSTANCE");
    qunsetenv("MODAVD_KEYMAP_MANAGED_CONTEXT");
    qputenv("MODAVD_KEYMAP_CLI", QString::fromLocal8Bit(argv[1]).toUtf8());
    const QString source = dir.filePath("source.snapshot.json");
    qputenv("MODAVD_KEYMAP_DOCUMENT", source.toUtf8());
    require(modavd::keymap::isStandaloneSnapshot(), "Missing standalone context");
    qputenv("MODAVD_KEYMAP_ROOT", dir.path().toUtf8());
    qputenv("MODAVD_KEYMAP_INSTANCE", "1");
    require(modavd::keymap::isStandaloneSnapshot(), "Unrelated managed instance claimed snapshot");
    const QByteArray original = R"({
        "schemaVersion":1,"revision":7,"activeProfileId":"p","enabled":true,"profiles":[
          {"id":"p","name":"Space","viewport":{"displayId":0,"width":1280,"height":720,"rotation":0},
           "bindings":[{"id":"b","trigger":{"type":"button","device":"keyboard","code":"Space"},
                        "action":{"type":"tap","point":[0.5,0.5],"durationMs":50}}]}]})";
    QFile file(source);
    require(file.open(QIODevice::WriteOnly) && file.write(original) == original.size(), "Writing fixture failed");
    file.close();
    QString error;
    auto draft = modavd::keymap::loadDocument(&error);
    require(error.isEmpty(), "Loading fixture failed");
    draft["showHints"] = true;
    auto save = [&](const QString& target, const QJsonObject& document, int writers) {
        QEventLoop loop;
        int done = 0, successes = 0;
        for (int i = 0; i < writers; ++i) {
            modavd::keymap::saveDraftCopy(&app, target, document, [&](QString failure) {
                if (failure.isEmpty()) {
                    ++successes;
                } else {
                    std::fprintf(stderr, "%s\n", failure.toUtf8().constData());
                }
                if (++done == writers) loop.quit();
            });
        }
        if (done != writers) loop.exec();
        return successes;
    };
    const QString target = dir.filePath("copy.snapshot.json");
    require(save(source, draft, 1) == 0, "Overwrote original");
    require(save(target, draft, 2) == 1, "Competing copies did not publish exactly once");
    const auto published = readBytes(target);
    require(save(target, draft, 1) == 0 && readBytes(target) == published, "Overwrote existing copy");
    require(readBytes(source) == original, "Source changed");

    qputenv("MODAVD_KEYMAP_DOCUMENT", target.toUtf8());
    const auto copy = modavd::keymap::loadDocument(&error);
    const auto profile = copy["profiles"].toArray().first().toObject();
    const auto binding = profile["bindings"].toArray().first().toObject();
    require(error.isEmpty() && copy["revision"].toInt(-1) == 0 && copy["enabled"].toBool() &&
            copy["showHints"].toBool() && copy["activeProfileId"] == profile["id"] &&
            profile["id"].toString() != "p" && binding["id"].toString() != "b" &&
            binding["trigger"].toObject()["code"] == "Space", "Reopened snapshot differs");

    // Deleting the last selected profile in an enabled editor leaves the
    // source's enabled preference on the draft until it is saved.
    require(draft["enabled"].toBool(), "Fixture must start enabled");
    draft["profiles"] = QJsonArray{};
    draft["activeProfileId"] = "";
    const QString empty = dir.filePath("empty.snapshot.json");
    require(save(empty, draft, 1) == 1, "Could not copy an empty disabled snapshot");
    qputenv("MODAVD_KEYMAP_DOCUMENT", empty.toUtf8());
    const auto disabled = modavd::keymap::loadDocument(&error);
    require(!disabled.isEmpty() && !disabled["enabled"].toBool() &&
            disabled["profiles"].toArray().isEmpty(), "Disabled copy did not reopen");

    draft["activeProfileId"] = "missing";
    const QString invalid = dir.filePath("invalid.snapshot.json");
    require(save(invalid, draft, 1) == 0 && !QFile::exists(invalid), "Published rejected draft");
    require(QDir(dir.path()).entryList(
                QDir::Files | QDir::Hidden | QDir::NoDotAndDotDot).size() == 3, "Left a partial file");

    // Recover the managed draft through the same import command as the manager.
    const QString avd = dir.filePath("avd/mas_1.avd");
    require(QDir().mkpath(avd), "Could not create managed fixture");
    for (const QString& path : {dir.filePath("avd/mas_1.ini"), avd + "/config.ini"}) {
        QFile ini(path);
        require(ini.open(QIODevice::WriteOnly), "Could not initialize test instance");
        ini.write("avd.ini.encoding=UTF-8\n");
    }
    const QString managed = avd + "/modavd-keymap.json";
    qputenv("MODAVD_KEYMAP_DOCUMENT", managed.toUtf8());
    require(modavd::keymap::isStandaloneSnapshot(), "Legacy launch without explicit ownership claimed an instance");
    qputenv("MODAVD_KEYMAP_MANAGED_CONTEXT", "{");
    require(modavd::keymap::isStandaloneSnapshot(), "Invalid managed context claimed an instance");
    const auto owner = [&](const QString& document) {
        return QJsonDocument(QJsonObject{{"root", dir.path()}, {"instance", 1}, {"document", document}})
                .toJson(QJsonDocument::Compact);
    };
    qputenv("MODAVD_KEYMAP_DOCUMENT", source.toUtf8());
    qputenv("MODAVD_KEYMAP_MANAGED_CONTEXT", owner(managed));
    require(modavd::keymap::isStandaloneSnapshot(), "Inherited context claimed a standalone snapshot");
    qputenv("MODAVD_KEYMAP_MANAGED_CONTEXT", owner(source));
    require(!modavd::keymap::isStandaloneSnapshot(), "Editor inferred storage layout instead of using the owner");
    qputenv("MODAVD_KEYMAP_ROOT", dir.filePath("another-root").toUtf8());
    require(modavd::keymap::isStandaloneSnapshot(), "Mismatched root claimed a document");
    qputenv("MODAVD_KEYMAP_ROOT", dir.path().toUtf8());
    qputenv("MODAVD_KEYMAP_INSTANCE", "2");
    require(modavd::keymap::isStandaloneSnapshot(), "Mismatched instance claimed a document");
    qputenv("MODAVD_KEYMAP_INSTANCE", "1");
    qputenv("MODAVD_KEYMAP_DOCUMENT", managed.toUtf8());
    qputenv("MODAVD_KEYMAP_MANAGED_CONTEXT", owner(managed));
    require(!modavd::keymap::isStandaloneSnapshot(), "New managed document classified as snapshot");
    const auto cli = [&](QStringList args, QByteArray input) {
        QProcess child;
        child.start(QString::fromLocal8Bit(argv[1]),
                    QStringList{"--root", dir.path(), "keymap"} + args);
        require(child.waitForStarted(), "CLI did not start");
        child.write(input);
        child.closeWriteChannel();
        require(child.waitForFinished(5000) && child.exitCode() == 0, "CLI command failed");
        return QJsonDocument::fromJson(child.readAllStandardOutput()).object();
    };
    auto stale = QJsonDocument::fromJson(original).object();
    auto newer = stale;
    newer["revision"] = 0;
    newer["hintOpacity"] = 0.35;
    const auto winner = cli({"save", "1", "--expect-revision", "0"},
                            QJsonDocument(newer).toJson());
    const auto bytesBeforeExport = readBytes(managed);
    const QString exchange = dir.filePath("recovery.modavd-keymap.json");
    require(save(exchange, stale, 1) == 1 && bytesBeforeExport == readBytes(managed),
            "Exporting a stale draft changed the winner");
    const auto imported = cli({"import", "1", "--expect-revision", "1"}, readBytes(exchange));
    const auto all = imported["profiles"].toArray();
    require(all.size() == 2 && all.first() == winner["profiles"].toArray().first() &&
            imported["revision"].toInt() == 2 && imported["hintOpacity"].toDouble() == 0.35 &&
            imported["activeProfileId"] == "p" && all.last().toObject()["id"] != "p" &&
            all.last().toObject()["bindings"].toArray().first().toObject()["id"] != "b",
            "Import did not preserve the winner and create an independent copy");
    const auto saveManaged = [&](const QJsonObject& draft, QJsonObject& result) {
        QString error;
        QEventLoop loop;
        modavd::keymap::saveDocument(&app, draft, [&](QJsonObject saved, QString problem) {
            result = saved;
            error = problem;
            loop.quit();
        });
        loop.exec();
        return error;
    };
    QJsonObject result;
    require(saveManaged(imported, result).isEmpty() && result["revision"].toInt() == 3,
            "Managed save did not read the CLI result");
    const auto current = result;
    auto conflict = saveManaged(imported, result);
    require(conflict.contains("copy") || conflict.contains(QStringLiteral("另存草稿")),
            "Revision conflict did not offer draft recovery");
#ifdef _WIN32
    const QString lockPath = dir.filePath("avd/.mas_1.config.lock");
    HANDLE h = CreateFileW(reinterpret_cast<LPCWSTR>(lockPath.utf16()), GENERIC_READ | GENERIC_WRITE,
                           FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr,
                           OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    OVERLAPPED lock{};
    require(h != INVALID_HANDLE_VALUE && LockFileEx(h, LOCKFILE_EXCLUSIVE_LOCK | LOCKFILE_FAIL_IMMEDIATELY,
                0, MAXDWORD, MAXDWORD, &lock), "Could not take the instance config lock");
    auto busy = saveManaged(current, result);
    CloseHandle(h);
    require(busy.contains("busy") || busy.contains(QStringLiteral("配置正被占用")),
            "Temporary config lock was reported as a revision conflict or process timeout");
#endif
    return 0;
}
