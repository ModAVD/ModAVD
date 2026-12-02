# Keymap copy regression

Use Windows, Qt 6, a QEMU checkout with the patches above this directory applied, and a ModAVD CLI or desktop manager that supports the `keymap` command. Configure this CMake project with `QEMU_SOURCE_DIR`, `MODAVD_CLI`, and the Qt `CMAKE_PREFIX_PATH`. Build it and run `ctest -C Release --output-on-failure`.

To verify a standalone snapshot, set `MODAVD_KEYMAP_DOCUMENT` to the absolute path of an instance-format document and launch the windowed Windows emulator directly. Edit the document and choose **Save a copy** with a new `.snapshot.json` filename. The current window continues to use the original. Set the same environment variable to the copy's path and restart to use it. **Pause** and **Resume** affect the current standalone session. The packaged emulator uses the bundled validator. Set `MODAVD_KEYMAP_CLI` to select a compatible ModAVD executable explicitly.

After a managed save fails, **Save a copy** exports a `.modavd-keymap.json` exchange file. Import it in the manager to recover the draft profiles with fresh IDs. The destination keeps its selected profile, enabled state, and hint settings.
