//! prepfix desktop app.
//!
//! A window around the same local page that `prepfix-web` serves. On start it runs the bundled
//! prepfix server (Python, frozen with PyInstaller) on 127.0.0.1, with the bundled Ghostscript
//! and tracedraw-cli, and shows the page once the server answers. The server stops with the app:
//! it is killed on exit, and it also stops by itself when its stdin pipe closes (after a crash).
//!
//! Customer files are worked on in a session folder in the system temp folder
//! (`<temp>/prepfix/session-*`). It is deleted when the app quits. Each running app holds a lock
//! on its folder's `lock` file, so at start any unlocked folder is a leftover from a crash and is
//! deleted too. Before quitting with fixed files nobody saved, the app asks.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs::{self, File, OpenOptions};
use std::io::{BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex, OnceLock};
use std::time::Duration;

use rand::RngCore;
use tauri::ipc::CapabilityBuilder;
use tauri::{AppHandle, Manager, RunEvent, Url, WebviewUrl, WebviewWindowBuilder, WindowEvent};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
use tauri_plugin_opener::OpenerExt;

/// Port of the running prepfix server, set once it has started.
static PORT: OnceLock<u16> = OnceLock::new();
const READY_LINE: &str = "prepfix: http://127.0.0.1:";
const START_TIMEOUT: Duration = Duration::from_secs(90);

#[derive(Default)]
struct Server {
    child: Mutex<Option<Child>>,
    // Held open for the life of the app; the server exits when this pipe closes.
    stdin: Mutex<Option<ChildStdin>>,
    // This app's folder in the system temp folder, and the locked file that marks it in use.
    session: Mutex<Option<PathBuf>>,
    lock: Mutex<Option<File>>,
}

impl Server {
    /// Stop the server, then delete the session folder with every customer file in it.
    fn stop(&self) {
        self.stdin.lock().unwrap().take();
        if let Some(mut c) = self.child.lock().unwrap().take() {
            let _ = c.kill();
            let _ = c.wait();
        }
        self.lock.lock().unwrap().take();
        if let Some(dir) = self.session.lock().unwrap().take() {
            let _ = fs::remove_dir_all(dir);
        }
    }
}

/// What the page last said about results nobody has saved, in the page's language.
#[derive(Clone)]
struct QuitPrompt {
    message: String,
    quit: String,
    cancel: String,
}

#[derive(Default)]
struct Unsaved {
    prompt: Mutex<Option<QuitPrompt>>,
    confirmed: AtomicBool,
    asking: AtomicBool,
}

/// True when the app may close now. Otherwise it asks (once) and quits if the person agrees.
fn may_quit(app: &AppHandle) -> bool {
    let st = app.state::<Unsaved>();
    if st.confirmed.load(Ordering::SeqCst) {
        return true;
    }
    let Some(p) = st.prompt.lock().unwrap().clone() else {
        return true;
    };
    if st.asking.swap(true, Ordering::SeqCst) {
        return false; // the question is already on screen
    }
    let handle = app.clone();
    app.dialog()
        .message(p.message)
        .title("prepfix")
        .kind(MessageDialogKind::Warning)
        .buttons(MessageDialogButtons::OkCancelCustom(p.quit, p.cancel))
        .show(move |quit| {
            let st = handle.state::<Unsaved>();
            st.asking.store(false, Ordering::SeqCst);
            if quit {
                st.confirmed.store(true, Ordering::SeqCst);
                handle.exit(0);
            }
        });
    false
}

/// macOS: Tauri's standard menu, but with our own Quit item. The standard one tells macOS
/// to end the app straight away, so ⌘Q never reached the "not saved" question.
#[cfg(target_os = "macos")]
fn app_menu(app: &AppHandle) -> tauri::Result<tauri::menu::Menu<tauri::Wry>> {
    use tauri::menu::{Menu, MenuItem, MenuItemKind};
    let menu = Menu::default(app)?;
    if let Some(MenuItemKind::Submenu(app_sub)) = menu.items()?.into_iter().next() {
        if let Some(standard_quit) = app_sub.items()?.pop() {
            app_sub.remove(&standard_quit)?;
        }
        let name = app.package_info().name.clone();
        app_sub.append(&MenuItem::with_id(app, "quit", format!("Quit {name}"), true, Some("CmdOrCtrl+Q"))?)?;
    }
    Ok(menu)
}

#[cfg(target_os = "macos")]
static MAC_APP: OnceLock<AppHandle> = OnceLock::new();

/// macOS: Dock > Quit, logging out and a quit request from another app all ask the app
/// delegate `applicationShouldTerminate:` first. tao's delegate (class `TaoAppDelegateParent`)
/// doesn't implement it, so AppKit quit at once, past the "not saved" question. This adds
/// the method to that class: it gives the same answer as ⌘Q (may_quit), and when the question
/// is on screen it says "not now"; "Quit anyway" then quits through app.exit().
#[cfg(target_os = "macos")]
fn hook_should_terminate(app: &AppHandle) {
    use objc2::runtime::{AnyClass, AnyObject, Imp, Sel};
    use objc2::{class, msg_send, sel};

    unsafe extern "C-unwind" fn should_terminate(
        _this: *mut AnyObject,
        _cmd: Sel,
        _sender: *mut AnyObject,
    ) -> usize {
        const CANCEL: usize = 0; // NSTerminateCancel
        const NOW: usize = 1; // NSTerminateNow
        match MAC_APP.get() {
            Some(app) if !may_quit(app) => CANCEL,
            _ => NOW,
        }
    }

    let _ = MAC_APP.set(app.clone());
    let Some(cls) = AnyClass::get(c"TaoAppDelegateParent") else {
        return; // a newer tao renamed it: ⌘Q still asks, the Dock won't
    };
    unsafe {
        let f: unsafe extern "C-unwind" fn(*mut AnyObject, Sel, *mut AnyObject) -> usize =
            should_terminate;
        let imp: Imp = std::mem::transmute(f);
        let cls = cls as *const AnyClass as *mut AnyClass;
        if !objc2::ffi::class_addMethod(cls, sel!(applicationShouldTerminate:), imp, c"Q@:@".as_ptr()).as_bool() {
            return; // tao implements it itself now
        }
        // Set the same delegate again so AppKit looks at what it answers afresh.
        let ns_app: *mut AnyObject = msg_send![class!(NSApplication), sharedApplication];
        let delegate: *mut AnyObject = msg_send![ns_app, delegate];
        let _: () = msg_send![ns_app, setDelegate: std::ptr::null_mut::<AnyObject>()];
        let _: () = msg_send![ns_app, setDelegate: delegate];
    }
}

/// Pages the window may show: the local loading page and our own server, nothing else.
fn is_ours(url: &Url) -> bool {
    match url.scheme() {
        "tauri" => true,
        "http" | "https" if url.host_str() == Some("tauri.localhost") => true,
        "http" => {
            url.host_str() == Some("127.0.0.1")
                && PORT.get().is_some_and(|p| url.port() == Some(*p))
        }
        _ => false,
    }
}

// ------------------------------------------------------------------ commands for the page

#[tauri::command]
async fn pick_folder(app: AppHandle, title: String, start: Option<String>) -> Option<String> {
    let mut dialog = app.dialog().file().set_title(title);
    if let Some(dir) = start.filter(|s| Path::new(s).is_dir()) {
        dialog = dialog.set_directory(dir);
    }
    dialog
        .blocking_pick_folder()
        .and_then(|p| p.into_path().ok())
        .map(|p| p.display().to_string())
}

#[tauri::command]
fn reveal(app: AppHandle, path: String) -> Result<(), String> {
    app.opener().reveal_item_in_dir(path).map_err(|e| e.to_string())
}

/// Open a saved result with the app this computer uses for that file type (CorelDRAW for
/// .cdr on the designers' PCs).
#[tauri::command]
fn open_path(app: AppHandle, path: String) -> Result<(), String> {
    if !Path::new(&path).is_file() {
        return Err("That file is no longer there.".into());
    }
    app.opener()
        .open_path(path, None::<&str>)
        .map_err(|e| e.to_string())
}

/// The page reports how many fixed files are not saved yet (0 = nothing to ask on quit).
#[tauri::command]
fn set_unsaved(
    state: tauri::State<'_, Unsaved>,
    count: u32,
    message: String,
    quit: String,
    cancel: String,
) {
    if count == 0 && std::env::var_os("PREPFIX_DIAG_UNSAVED").is_some() {
        return; // keep the test aid's prompt (see setup)
    }
    *state.prompt.lock().unwrap() = (count > 0).then_some(QuitPrompt { message, quit, cancel });
}

#[tauri::command]
fn open_url(app: AppHandle, url: String) -> Result<(), String> {
    let u = Url::parse(&url).map_err(|e| e.to_string())?;
    if u.scheme() != "https" && u.scheme() != "http" {
        return Err("only web links can be opened".into());
    }
    app.opener()
        .open_url(u.as_str(), None::<&str>)
        .map_err(|e| e.to_string())
}

// ------------------------------------------------------------------ server

fn new_token() -> String {
    let mut b = [0u8; 24];
    rand::rng().fill_bytes(&mut b);
    b.iter().map(|x| format!("{x:02x}")).collect()
}

fn exe(name: &str) -> String {
    if cfg!(windows) {
        format!("{name}.exe")
    } else {
        name.to_string()
    }
}

/// ~/.prepfix: the same folder the frozen server uses for work/, fonts/ and settings.
fn prepfix_home(app: &AppHandle) -> PathBuf {
    app.path()
        .home_dir()
        .unwrap_or_else(|_| std::env::temp_dir())
        .join(".prepfix")
}

/// Delete session folders that no running prepfix holds a lock on (left by a crash).
fn sweep(base: &Path) {
    for entry in fs::read_dir(base).into_iter().flatten().flatten() {
        let dir = entry.path();
        if !dir.is_dir() || !entry.file_name().to_string_lossy().starts_with("session-") {
            continue;
        }
        // The lock is released when `f` is dropped, before the folder is removed.
        let free = match File::open(dir.join("lock")) {
            Ok(f) => f.try_lock().is_ok(),
            Err(_) => true,
        };
        if free {
            let _ = fs::remove_dir_all(&dir);
        }
    }
}

/// Make this app's session folder in the system temp folder and lock it.
fn new_session(app: &AppHandle, token: &str) -> Result<PathBuf, String> {
    let base = std::env::temp_dir().join("prepfix");
    fs::create_dir_all(&base).map_err(|e| e.to_string())?;
    sweep(&base);
    let dir = base.join(format!("session-{}", &token[..12]));
    fs::create_dir_all(dir.join("work")).map_err(|e| e.to_string())?;
    let lock = File::create(dir.join("lock")).map_err(|e| e.to_string())?;
    lock.try_lock().map_err(|e| e.to_string())?;
    let state = app.state::<Server>();
    *state.lock.lock().unwrap() = Some(lock);
    *state.session.lock().unwrap() = Some(dir.clone());
    Ok(dir)
}

/// Copy the server's output into ~/.prepfix/desktop.log (and keep the pipe drained).
fn drain(src: impl Read + Send + 'static, log: Arc<Mutex<File>>, ready: Option<mpsc::Sender<u16>>) {
    std::thread::spawn(move || {
        let mut ready = ready;
        for line in BufReader::new(src).lines().map_while(Result::ok) {
            if let Some(tx) = ready.as_ref() {
                if let Some(rest) = line.strip_prefix(READY_LINE) {
                    let digits: String = rest.chars().take_while(|c| c.is_ascii_digit()).collect();
                    if let Ok(port) = digits.parse() {
                        let _ = tx.send(port);
                        ready = None;
                    }
                }
            }
            let _ = writeln!(log.lock().unwrap(), "{line}");
        }
    });
}

fn start_server(app: &AppHandle, token: &str) -> Result<u16, String> {
    let payload = app
        .path()
        .resource_dir()
        .map_err(|e| e.to_string())?
        .join("payload");
    let server = payload.join("server").join(exe("prepfix-server"));
    let gs = payload.join("bin").join(exe(if cfg!(windows) { "gswin64c" } else { "gs" }));
    let td = payload.join("bin").join(exe("tracedraw-cli"));
    let pt = payload.join("bin").join(exe("potrace"));
    if !server.exists() {
        return Err(format!("The prepfix server is missing from the app: {}", server.display()));
    }

    let session = new_session(app, token)?;
    fs::create_dir_all(prepfix_home(app)).map_err(|e| e.to_string())?;
    // The log names customer files, so it lives (and goes) with the session folder.
    let log_path = session.join("desktop.log");
    let log = OpenOptions::new()
        .create(true)
        .write(true)
        .truncate(true)
        .open(&log_path)
        .map_err(|e| e.to_string())?;
    let log = Arc::new(Mutex::new(log));

    let mut cmd = Command::new(&server);
    cmd.env("PORT", "0")
        .env("PREPFIX_DESKTOP_TOKEN", token)
        .env("PREPFIX_WORK", session.join("work"))
        .env("PREPFIX_GS", &gs)
        .env("TRACEDRAW_CLI", &td)
        .env("PREPFIX_POTRACE", &pt)
        .env("PYTHONUNBUFFERED", "1")
        .env("PYTHONIOENCODING", "utf-8")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let mut child = cmd.spawn().map_err(|e| format!("Could not start the prepfix server: {e}"))?;

    let (tx, rx) = mpsc::channel();
    drain(child.stdout.take().unwrap(), log.clone(), Some(tx));
    drain(child.stderr.take().unwrap(), log, None);
    let state = app.state::<Server>();
    *state.stdin.lock().unwrap() = child.stdin.take();
    *state.child.lock().unwrap() = Some(child);

    rx.recv_timeout(START_TIMEOUT).map_err(|_| {
        format!(
            "The prepfix server did not start. Details are in {}",
            log_path.display()
        )
    })
}

fn show_error(app: &AppHandle, msg: &str) {
    if let Some(w) = app.get_webview_window("main") {
        let js = format!(
            "window.showError && window.showError({})",
            serde_json_string(msg)
        );
        let _ = w.eval(&js);
    }
}

/// A JSON string literal, for passing text into the loading page.
fn serde_json_string(s: &str) -> String {
    let mut out = String::from("\"");
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn boot(app: AppHandle) {
    let token = new_token();
    let port = match start_server(&app, &token) {
        Ok(p) => p,
        Err(e) => return show_error(&app, &e),
    };
    let _ = PORT.set(port);
    // The page may call our commands (choose folder, show in Finder, open a link) only from
    // this exact address.
    let cap = CapabilityBuilder::new("prepfix-page")
        .remote(format!("http://127.0.0.1:{port}"))
        .window("main")
        .permission("core:default")
        .permission("allow-pick-folder")
        .permission("allow-reveal")
        .permission("allow-open-url")
        .permission("allow-open-path")
        .permission("allow-set-unsaved");
    if let Err(e) = app.add_capability(cap) {
        return show_error(&app, &e.to_string());
    }
    let diag = if std::env::var_os("PREPFIX_DIAG").is_some() { "&diag=1" } else { "" };
    let version = &app.package_info().version;
    let url = Url::parse(&format!("http://127.0.0.1:{port}/?t={token}&v={version}{diag}")).unwrap();
    if let Some(w) = app.get_webview_window("main") {
        if let Err(e) = w.navigate(url) {
            show_error(&app, &e.to_string());
        }
    }
}

fn main() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .manage(Server::default())
        .manage(Unsaved::default())
        .invoke_handler(tauri::generate_handler![
            pick_folder,
            reveal,
            open_url,
            open_path,
            set_unsaved
        ])
        .on_menu_event(|app, event| {
            if event.id() == "quit" && may_quit(app) {
                app.exit(0);
            }
        })
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                if !may_quit(window.app_handle()) {
                    api.prevent_close();
                }
            }
        })
        .setup(|app| {
            #[cfg(target_os = "macos")]
            {
                app.set_menu(app_menu(app.handle())?)?;
                hook_should_terminate(app.handle());
            }
            // Test aid: start as if one fixed file were unsaved, to check every way of quitting.
            if std::env::var_os("PREPFIX_DIAG_UNSAVED").is_some() {
                *app.state::<Unsaved>().prompt.lock().unwrap() = Some(QuitPrompt {
                    message: "1 fixed file(s) are not saved yet. If you quit now, they are deleted.".into(),
                    quit: "Quit anyway".into(),
                    cancel: "Cancel".into(),
                });
            }
            let handle = app.handle().clone();
            WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                .title("prepfix")
                .inner_size(1200.0, 820.0)
                .min_inner_size(760.0, 560.0)
                // Let the page's own drop zone get the files (Windows needs this).
                .disable_drag_drop_handler()
                .on_navigation(move |url| {
                    if is_ours(url) {
                        return true;
                    }
                    if matches!(url.scheme(), "http" | "https") {
                        let _ = handle.opener().open_url(url.as_str(), None::<&str>);
                    }
                    false
                })
                .build()?;
            let handle = app.handle().clone();
            std::thread::spawn(move || boot(handle));
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building prepfix");

    app.run(|app, event| match event {
        // ⌘Q / Quit menu (code None); app.exit() after "Quit anyway" has a code.
        RunEvent::ExitRequested { code: None, api, .. } if !may_quit(app) => api.prevent_exit(),
        RunEvent::Exit => app.state::<Server>().stop(),
        _ => {}
    });
}
