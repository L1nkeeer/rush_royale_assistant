//! Phase 3: Lightweight Native Rust Web Shell & Orchestration IPC Server.
//!
//! Serves the prebuilt `ui_prototype` (`ui/web_dist/`) + game icon assets over an
//! embedded localhost HTTP/1.1 + SSE server, injecting a drop-in `QWebChannel`
//! compatible JS transport shim into `/index.html` so `ui_prototype` works
//! unmodified without `PyQt6` or `QtWebEngine` (~528 MB).

use pyo3::prelude::*;
use std::collections::VecDeque;
use std::fs;
use std::io::{BufRead, BufReader, ErrorKind, Read, Write};
use std::net::{Shutdown, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU16, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::JoinHandle;
use std::time::Duration;

const BRIDGE_SHIM_SCRIPT: &str = r#"<script>
window.__RUSHCODE_DESKTOP__ = true;
(function(){
  var snapListeners = [];
  var toastListeners = [];
  var noticeListeners = [];
  var latestRaw = "";
  function connectSSE(){
    try {
      var es = new EventSource("/api/events");
      es.addEventListener("snapshot", function(ev){
        if (ev && ev.data) {
          latestRaw = ev.data;
          for (var i = 0; i < snapListeners.length; i++) {
            try { snapListeners[i](ev.data); } catch(e) {}
          }
        }
      });
      es.addEventListener("toast", function(ev){
        if (ev && ev.data) {
          for (var i = 0; i < toastListeners.length; i++) {
            try { toastListeners[i](ev.data); } catch(e) {}
          }
        }
      });
      es.addEventListener("notice", function(ev){
        if (ev && ev.data) {
          for (var i = 0; i < noticeListeners.length; i++) {
            try { noticeListeners[i](ev.data); } catch(e) {}
          }
        }
      });
      es.onerror = function(){
        try { es.close(); } catch(e) {}
        setTimeout(connectSSE, 1000);
      };
    } catch(e) {}
  }
  function sendCmd(action, payloadJson){
    try {
      fetch("/api/command", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Rushcode-Action": String(action || "")
        },
        body: typeof payloadJson === "string" ? payloadJson : "{}"
      }).catch(function(){});
    } catch(e) {}
  }
  var bridgeObj = {
    getInitialState: function(cb){
      if (latestRaw) {
        if (cb) try { cb(latestRaw); } catch(e) {}
        return latestRaw;
      }
      fetch("/api/snapshot").then(function(r){ return r.text(); }).then(function(txt){
        if (txt) {
          latestRaw = txt;
          if (cb) try { cb(txt); } catch(e) {}
        }
      }).catch(function(){});
      return latestRaw;
    },
    dispatchCommand: function(action, payloadJson){ sendCmd(action, payloadJson); },
    windowMinimize: function(){ sendCmd("__window_minimize__", "{}"); },
    windowToggleMaximize: function(){ sendCmd("__window_maximize__", "{}"); },
    windowClose: function(){ sendCmd("__window_close__", "{}"); window.close(); },
    startWindowDrag: function(){ sendCmd("__window_drag__", "{}"); },
    snapshotUpdated: { connect: function(fn){ if (typeof fn === "function") snapListeners.push(fn); } },
    toastMessage: { connect: function(fn){ if (typeof fn === "function") toastListeners.push(fn); } },
    noticeRequested: { connect: function(fn){ if (typeof fn === "function") noticeListeners.push(fn); } }
  };
  window.qt = window.qt || { webChannelTransport: { _lightweight: true } };
  window.QWebChannel = function(_transport, callback){
    if (typeof callback === "function") {
      setTimeout(function(){ callback({ objects: { rushcodeBridge: bridgeObj } }); }, 0);
    }
  };
  connectSSE();
})();
</script>"#;

#[inline]
fn content_type_for(path: &Path) -> &'static str {
    match path
        .extension()
        .and_then(|e| e.to_str())
        .map(|s| s.to_ascii_lowercase())
        .as_deref()
    {
        Some("html" | "htm") => "text/html; charset=utf-8",
        Some("js" | "mjs") => "application/javascript; charset=utf-8",
        Some("css") => "text/css; charset=utf-8",
        Some("json") => "application/json; charset=utf-8",
        Some("svg") => "image/svg+xml",
        Some("png") => "image/png",
        Some("jpg" | "jpeg") => "image/jpeg",
        Some("webp") => "image/webp",
        Some("woff") => "font/woff",
        Some("woff2") => "font/woff2",
        Some("ttf") => "font/ttf",
        Some("ico") => "image/x-icon",
        _ => "application/octet-stream",
    }
}

fn resolve_asset_file(dist_root: &Path, raw_req_path: &str) -> Option<PathBuf> {
    let clean = raw_req_path
        .split('?')
        .next()
        .unwrap_or("")
        .trim_start_matches('/');
    let rel = if clean.is_empty() { "index.html" } else { clean };

    let candidate = dist_root.join(rel);
    if let Ok(canon) = candidate.canonicalize() {
        if canon.starts_with(dist_root) && canon.is_file() {
            return Some(canon);
        }
    }

    if rel.starts_with("unit_icons/") {
        if let Some(stem) = Path::new(rel).file_stem().and_then(|s| s.to_str()) {
            let low = stem.to_ascii_lowercase();
            let slug = low.replace('_', "");
            if let Some(assets_root) = dist_root
                .parent()
                .and_then(|p| p.parent())
                .map(|r| r.join("dataset").join("game_assets").join("units"))
            {
                if let Ok(assets_canon) = assets_root.canonicalize() {
                    for dir_name in [low, slug] {
                        for fname in ["reference_nobg.png", "reference.png"] {
                            let p = assets_canon.join(&dir_name).join(fname);
                            if let Ok(pc) = p.canonicalize() {
                                if pc.starts_with(&assets_canon) && pc.is_file() {
                                    return Some(pc);
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // SPA fallback to index.html for extension-less routes
    if !rel.contains('.') {
        let idx = dist_root.join("index.html");
        if idx.is_file() {
            return Some(idx);
        }
    }
    None
}

fn inject_shim_into_html(bytes: &[u8]) -> Vec<u8> {
    let text = String::from_utf8_lossy(bytes);
    if text.contains("window.__RUSHCODE_DESKTOP__") {
        return bytes.to_vec();
    }
    if let Some(pos) = text.find("</head>") {
        let mut out = String::with_capacity(text.len() + BRIDGE_SHIM_SCRIPT.len() + 2);
        out.push_str(&text[..pos]);
        out.push_str(BRIDGE_SHIM_SCRIPT);
        out.push_str(&text[pos..]);
        return out.into_bytes();
    }
    let mut out = String::with_capacity(text.len() + BRIDGE_SHIM_SCRIPT.len() + 2);
    out.push_str(BRIDGE_SHIM_SCRIPT);
    out.push_str(&text);
    out.into_bytes()
}

fn write_http_response(stream: &mut TcpStream, status: &str, ctype: &str, body: &[u8]) {
    let header = format!(
        "HTTP/1.1 {}\r\nContent-Type: {}\r\nContent-Length: {}\r\nCache-Control: no-cache\r\nAccess-Control-Allow-Origin: *\r\nConnection: close\r\n\r\n",
        status,
        ctype,
        body.len()
    );
    let _ = stream.write_all(header.as_bytes());
    let _ = stream.write_all(body);
    let _ = stream.flush();
}

fn broadcast_sse(clients: &Mutex<Vec<TcpStream>>, event: &str, data: &str) {
    let mut payload = String::with_capacity(event.len() + data.len() + 24);
    payload.push_str("event: ");
    payload.push_str(event);
    payload.push('\n');
    for line in data.lines() {
        payload.push_str("data: ");
        payload.push_str(line);
        payload.push('\n');
    }
    if data.is_empty() {
        payload.push_str("data: \n");
    }
    payload.push('\n');
    let raw = payload.as_bytes();

    if let Ok(mut guard) = clients.lock() {
        guard.retain_mut(|stream| stream.write_all(raw).is_ok() && stream.flush().is_ok());
    }
}

#[allow(clippy::too_many_arguments)]
fn handle_connection(
    mut stream: TcpStream,
    dist_root: &Path,
    latest_snapshot: &Arc<Mutex<String>>,
    commands: &Arc<Mutex<VecDeque<(String, String)>>>,
    sse_clients: &Arc<Mutex<Vec<TcpStream>>>,
) {
    // The listener is non-blocking; on Windows an accepted socket inherits
    // FIONBIO from it, which made read_line return WouldBlock mid-headers and
    // the handler answered + closed with unread bytes in the kernel buffer
    // (TCP RST -> ConnectionAbortedError on the client). Force blocking mode
    // before any request parsing.
    let _ = stream.set_nonblocking(false);
    let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));

    let cloned = match stream.try_clone() {
        Ok(s) => s,
        Err(_) => return,
    };
    let mut reader = BufReader::new(cloned);
    let mut req_line = String::new();
    if reader.read_line(&mut req_line).unwrap_or(0) == 0 {
        return;
    }
    let parts: Vec<&str> = req_line.split_whitespace().collect();
    if parts.len() < 2 {
        return;
    }
    let method = parts[0];
    let target_path = parts[1];

    let mut content_len = 0usize;
    let mut action_header = String::new();
    let header_deadline = std::time::Instant::now() + Duration::from_secs(5);
    loop {
        let mut hline = String::new();
        match reader.read_line(&mut hline) {
            Ok(0) => break,
            Ok(_) => {
                let trimmed = hline.trim();
                if trimmed.is_empty() {
                    break;
                }
                if let Some((k, v)) = trimmed.split_once(':') {
                    if k.eq_ignore_ascii_case("content-length") {
                        content_len = v.trim().parse::<usize>().unwrap_or(0).min(1024 * 1024);
                    } else if k.eq_ignore_ascii_case("x-rushcode-action") {
                        action_header = v.trim().to_string();
                    }
                }
            }
            Err(ref e)
                if matches!(
                    e.kind(),
                    ErrorKind::WouldBlock | ErrorKind::TimedOut | ErrorKind::Interrupted
                ) =>
            {
                if std::time::Instant::now() >= header_deadline {
                    return;
                }
                continue;
            }
            Err(_) => return,
        }
    }

    if method == "OPTIONS" {
        let header = "HTTP/1.1 204 No Content\r\nAccess-Control-Allow-Origin: *\r\nAccess-Control-Allow-Methods: GET, POST, OPTIONS\r\nAccess-Control-Allow-Headers: Content-Type, X-Rushcode-Action\r\nConnection: close\r\n\r\n";
        let _ = stream.write_all(header.as_bytes());
        let _ = stream.flush();
        let _ = stream.shutdown(Shutdown::Both);
        return;
    }

    if target_path == "/api/snapshot" && method == "GET" {
        let snap = latest_snapshot
            .lock()
            .map(|g| g.clone())
            .unwrap_or_else(|_| "{}".to_string());
        write_http_response(&mut stream, "200 OK", "application/json; charset=utf-8", snap.as_bytes());
        let _ = stream.shutdown(Shutdown::Both);
        return;
    }

    if target_path == "/api/command" && method == "POST" {
        let mut body_bytes = vec![0u8; content_len];
        if content_len > 0 && reader.read_exact(&mut body_bytes).is_err() {
            return;
        }
        let payload_str = String::from_utf8_lossy(&body_bytes).into_owned();
        if !action_header.is_empty() {
            if let Ok(mut q) = commands.lock() {
                if q.len() >= 512 {
                    q.pop_front();
                }
                q.push_back((action_header, if payload_str.is_empty() { "{}".to_string() } else { payload_str }));
            }
        }
        write_http_response(&mut stream, "200 OK", "application/json; charset=utf-8", b"{\"ok\":true}");
        let _ = stream.shutdown(Shutdown::Both);
        return;
    }

    if target_path == "/api/events" && method == "GET" {
        let sse_hdr = "HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-cache\r\nAccess-Control-Allow-Origin: *\r\nConnection: keep-alive\r\n\r\n";
        if stream.write_all(sse_hdr.as_bytes()).is_err() {
            return;
        }
        let initial = latest_snapshot.lock().map(|g| g.clone()).unwrap_or_default();
        if !initial.is_empty() {
            let frame = format!("event: snapshot\ndata: {}\n\n", initial.replace('\n', " "));
            if stream.write_all(frame.as_bytes()).is_err() {
                return;
            }
        }
        let _ = stream.flush();
        if let Ok(mut list) = sse_clients.lock() {
            list.push(stream);
        }
        return;
    }

    if target_path == "/health" {
        write_http_response(&mut stream, "200 OK", "application/json; charset=utf-8", b"{\"status\":\"ok\"}");
        return;
    }

    if let Some(file_path) = resolve_asset_file(dist_root, target_path) {
        if let Ok(raw) = fs::read(&file_path) {
            let ctype = content_type_for(&file_path);
            let is_html = file_path
                .extension()
                .and_then(|e| e.to_str())
                .is_some_and(|e| e.eq_ignore_ascii_case("html"));
            if is_html {
                let injected = inject_shim_into_html(&raw);
                write_http_response(&mut stream, "200 OK", ctype, &injected);
            } else {
                write_http_response(&mut stream, "200 OK", ctype, &raw);
            }
            let _ = stream.shutdown(Shutdown::Both);
            return;
        }
    }

    write_http_response(&mut stream, "404 Not Found", "text/plain; charset=utf-8", b"Not found");
    let _ = stream.shutdown(Shutdown::Both);
}

/// Native Rust HTTP + SSE server replacing QtWebEngine's custom URL scheme & QWebChannel.
#[pyclass]
pub struct NativeWebShellServer {
    dist_root: PathBuf,
    port: Arc<AtomicU16>,
    stop_flag: Arc<AtomicBool>,
    latest_snapshot: Arc<Mutex<String>>,
    commands: Arc<Mutex<VecDeque<(String, String)>>>,
    sse_clients: Arc<Mutex<Vec<TcpStream>>>,
    worker: Option<JoinHandle<()>>,
}

#[pymethods]
impl NativeWebShellServer {
    #[new]
    pub fn new(dist_root: &str) -> Self {
        let raw = PathBuf::from(dist_root);
        let canon = raw.canonicalize().unwrap_or(raw);
        Self {
            dist_root: canon,
            port: Arc::new(AtomicU16::new(0)),
            stop_flag: Arc::new(AtomicBool::new(false)),
            latest_snapshot: Arc::new(Mutex::new("{}".to_string())),
            commands: Arc::new(Mutex::new(VecDeque::with_capacity(32))),
            sse_clients: Arc::new(Mutex::new(Vec::new())),
            worker: None,
        }
    }

    /// Starts the background TCP/HTTP/SSE listener on `127.0.0.1:<port>` (0 = ephemeral).
    #[pyo3(signature = (port = 0))]
    pub fn start(&mut self, port: u16) -> PyResult<u16> {
        let cur = self.port.load(Ordering::Acquire);
        if cur != 0 && self.worker.as_ref().is_some_and(|w| !w.is_finished()) {
            return Ok(cur);
        }
        self.stop_flag.store(false, Ordering::Release);
        let listener = TcpListener::bind(("127.0.0.1", port))
            .map_err(|e| pyo3::exceptions::PyOSError::new_err(e.to_string()))?;
        let bound_port = listener
            .local_addr()
            .map_err(|e| pyo3::exceptions::PyOSError::new_err(e.to_string()))?
            .port();
        listener
            .set_nonblocking(true)
            .map_err(|e| pyo3::exceptions::PyOSError::new_err(e.to_string()))?;

        self.port.store(bound_port, Ordering::Release);
        let stop_ref = Arc::clone(&self.stop_flag);
        let dist = self.dist_root.clone();
        let snap_ref = Arc::clone(&self.latest_snapshot);
        let cmd_ref = Arc::clone(&self.commands);
        let sse_ref = Arc::clone(&self.sse_clients);

        let handle = std::thread::Builder::new()
            .name("rr-web-shell".to_string())
            .spawn(move || {
                while !stop_ref.load(Ordering::Acquire) {
                    match listener.accept() {
                        Ok((stream, _addr)) => {
                            let d = dist.clone();
                            let s = Arc::clone(&snap_ref);
                            let c = Arc::clone(&cmd_ref);
                            let sse = Arc::clone(&sse_ref);
                            std::thread::spawn(move || {
                                handle_connection(stream, &d, &s, &c, &sse);
                            });
                        }
                        Err(ref e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                            std::thread::sleep(Duration::from_millis(12));
                        }
                        Err(_) => {
                            std::thread::sleep(Duration::from_millis(25));
                        }
                    }
                }
            })
            .map_err(|e| pyo3::exceptions::PyRuntimeError::new_err(e.to_string()))?;

        self.worker = Some(handle);
        Ok(bound_port)
    }

    pub fn stop(&mut self) {
        self.stop_flag.store(true, Ordering::Release);
        if let Some(h) = self.worker.take() {
            let _ = h.join();
        }
        if let Ok(mut guard) = self.sse_clients.lock() {
            guard.clear();
        }
        self.port.store(0, Ordering::Release);
    }

    pub fn port(&self) -> u16 {
        self.port.load(Ordering::Acquire)
    }

    pub fn url(&self) -> String {
        let p = self.port.load(Ordering::Acquire);
        if p == 0 {
            String::new()
        } else {
            format!("http://127.0.0.1:{}/index.html", p)
        }
    }

    pub fn publish_snapshot_json(&self, py: Python<'_>, raw_json: String) {
        py.detach(move || {
            if let Ok(mut g) = self.latest_snapshot.lock() {
                *g = raw_json.clone();
            }
            broadcast_sse(&self.sse_clients, "snapshot", &raw_json);
        });
    }

    pub fn push_toast(&self, py: Python<'_>, message: String) {
        py.detach(move || {
            broadcast_sse(&self.sse_clients, "toast", &message);
        });
    }

    pub fn push_notice_json(&self, py: Python<'_>, raw_json: String) {
        py.detach(move || {
            broadcast_sse(&self.sse_clients, "notice", &raw_json);
        });
    }

    pub fn drain_commands(&self) -> Vec<(String, String)> {
        if let Ok(mut q) = self.commands.lock() {
            q.drain(..).collect()
        } else {
            Vec::new()
        }
    }

    pub fn client_count(&self) -> usize {
        self.sse_clients.lock().map(|g| g.len()).unwrap_or(0)
    }
}

impl Drop for NativeWebShellServer {
    fn drop(&mut self) {
        self.stop();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    #[test]
    fn http_server_serves_injected_html_and_collects_commands() {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let tmp_dir = std::env::temp_dir().join(format!("rr_web_shell_test_{}", nonce));
        fs::create_dir_all(&tmp_dir).unwrap();
        fs::write(
            tmp_dir.join("index.html"),
            "<!doctype html><html><head></head><body><div id='root'></div></body></html>",
        )
        .unwrap();

        let mut srv = NativeWebShellServer::new(tmp_dir.to_str().unwrap());
        let port = srv.start(0).expect("bind localhost");
        assert!(port > 0);

        // 1. Check HTML injection
        let mut s1 = TcpStream::connect(("127.0.0.1", port)).unwrap();
        s1.write_all(b"GET /index.html HTTP/1.1\r\nHost: localhost\r\n\r\n")
            .unwrap();
        let mut resp1 = String::new();
        s1.read_to_string(&mut resp1).unwrap();
        assert!(resp1.contains("200 OK"));
        assert!(resp1.contains("window.__RUSHCODE_DESKTOP__ = true"));
        assert!(resp1.contains("window.QWebChannel"));

        // 2. Check POST command dispatch
        let body = b"{\"mode\":\"auto\"}";
        let req2 = format!(
            "POST /api/command HTTP/1.1\r\nHost: localhost\r\nX-Rushcode-Action: set_mode\r\nContent-Length: {}\r\n\r\n",
            body.len()
        );
        let mut s2 = TcpStream::connect(("127.0.0.1", port)).unwrap();
        s2.write_all(req2.as_bytes()).unwrap();
        s2.write_all(body).unwrap();
        let mut resp2 = String::new();
        s2.read_to_string(&mut resp2).unwrap();
        assert!(resp2.contains("200 OK"));

        let cmds = srv.drain_commands();
        assert_eq!(cmds.len(), 1);
        assert_eq!(cmds[0].0, "set_mode");
        assert_eq!(cmds[0].1, "{\"mode\":\"auto\"}");

        // 3. Regression: accepted sockets must not inherit non-blocking mode
        // from the listener.  Repeated GETs and a request split across two
        // writes must all answer cleanly (no RST / connection abort).
        *srv.latest_snapshot.lock().unwrap() = "{\"ok\":true}".to_string();
        for i in 0..24 {
            let mut c = TcpStream::connect(("127.0.0.1", port)).unwrap();
            let req = b"GET /api/snapshot HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n";
            if i % 2 == 0 {
                c.write_all(req).unwrap();
            } else {
                c.write_all(&req[..18]).unwrap();
                std::thread::sleep(Duration::from_millis(15));
                c.write_all(&req[18..]).unwrap();
            }
            let mut resp = String::new();
            c.read_to_string(&mut resp).unwrap();
            assert!(resp.contains("200 OK"), "request {i} failed: {resp:?}");
            assert!(resp.contains("{\"ok\":true}"), "request {i} body: {resp:?}");
        }

        srv.stop();
        let _ = fs::remove_dir_all(&tmp_dir);
    }
}
