//! BhaiAI Desktop shell (Phase 1).
//!
//! On startup we best-effort spawn the Python backend
//! (`backend/.venv/bin/uvicorn app.main:app` on 127.0.0.1:8765) and kill it
//! when the app exits. Search order:
//!   1. $BHAI_BACKEND_BIN          (explicit path to the uvicorn binary)
//!   2. walking up from the current exe looking for `backend/.venv/bin/uvicorn`
//!      (works for `cargo tauri dev` from the workspace and for a dev tree)
//! If neither is found the UI still opens and shows how to start the backend
//! manually — the shell never blocks on the backend.

use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;

use tauri::{Manager, RunEvent, WindowEvent};

struct BackendProcess(Mutex<Option<Child>>);

fn find_uvicorn() -> Option<PathBuf> {
    if let Ok(p) = std::env::var("BHAI_BACKEND_BIN") {
        let pb = PathBuf::from(p);
        if pb.exists() {
            return Some(pb);
        }
    }
    let exe = std::env::current_exe().ok()?;
    let mut dir = exe.parent()?.to_path_buf();
    loop {
        let candidate = dir.join("backend/.venv/bin/uvicorn");
        if candidate.exists() {
            return Some(candidate);
        }
        // apps/desktop/src-tauri/target/debug/<exe> -> workspace root is 5 up
        if !dir.pop() {
            return None;
        }
    }
}

fn backend_workdir(uvicorn: &PathBuf) -> PathBuf {
    // .../backend/.venv/bin/uvicorn -> .../backend
    uvicorn
        .parent()
        .and_then(|p| p.parent())
        .and_then(|p| p.parent())
        .map(|p| p.to_path_buf())
        .unwrap_or_else(|| PathBuf::from("."))
}

fn spawn_backend() -> Option<Child> {
    let uvicorn = find_uvicorn()?;
    let workdir = backend_workdir(&uvicorn);
    eprintln!("[bhai-ai] starting backend: {:?} (cwd {:?})", uvicorn, workdir);
    Command::new(uvicorn)
        .args(["app.main:app", "--host", "127.0.0.1", "--port", "8765"])
        .current_dir(&workdir)
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .ok()
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .setup(|app| {
            if let Some(child) = spawn_backend() {
                app.manage(BackendProcess(Mutex::new(Some(child))));
            } else {
                app.manage(BackendProcess(Mutex::new(None)));
                eprintln!(
                    "[bhai-ai] backend binary not found; start it manually: \
                     cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8765"
                );
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building BhaiAI Desktop");

    app.run(|app_handle, event| match event {
        RunEvent::WindowEvent {
            label,
            event: WindowEvent::Destroyed,
            ..
        } if label == "main" => {
            if let Some(state) = app_handle.try_state::<BackendProcess>() {
                if let Ok(mut guard) = state.0.lock() {
                    if let Some(mut child) = guard.take() {
                        let _ = child.kill();
                        let _ = child.wait();
                    }
                }
            }
        }
        _ => {}
    });
}
