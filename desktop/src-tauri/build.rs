fn main() {
    // Declare the app's own commands as permissions (allow-pick-folder, allow-reveal,
    // allow-open-url, allow-open-path, allow-set-unsaved). The page comes from the local
    // server, which Tauri treats as a remote origin, so it may call only the commands its
    // capability grants (see main.rs).
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&[
            "pick_folder",
            "reveal",
            "open_url",
            "open_path",
            "set_unsaved",
        ]),
    ))
    .expect("failed to run tauri-build");
}
