//! Minimal WebSocket client over a plain TCP stream - localhost only.
//!
//! The app talks to obs-websocket (:4455) and the LIVE Studio CDP (:9222), both
//! plain ws:// endpoints. Pulling in a full WebSocket/TLS stack dragged the
//! `ring` crate (a C compiler dependency) into the build, which is not
//! installed. This implements the RFC 6455 handshake + framing we actually use:
//! masked client text frames, unmasked server text frames, and pings answered
//! with pongs.

use std::io::{Read, Write};
use std::net::TcpStream;
use std::time::Duration;

pub struct Ws {
    stream: TcpStream,
}

impl Ws {
    pub fn connect(host: &str, port: u16, path: &str) -> Result<Ws, String> {
        let mut stream = TcpStream::connect((host, port))
            .map_err(|e| format!("connect {host}:{port} failed: {e}"))?;
        stream
            .set_read_timeout(Some(Duration::from_secs(30)))
            .map_err(|e| e.to_string())?;

        let key = {
            use std::collections::hash_map::RandomState;
            use std::hash::{BuildHasher, Hasher};
            let mut h = RandomState::new().build_hasher();
            h.write_u128(std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_nanos())
                .unwrap_or(0));
            h.finish().to_be_bytes()
        };
        let key = base64::Engine::encode(&base64::engine::general_purpose::STANDARD, key);

        let req = format!(
            "GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        );
        stream.write_all(req.as_bytes()).map_err(|e| e.to_string())?;
        stream.flush().map_err(|e| e.to_string())?;

        // read headers
        let mut buf = Vec::new();
        let mut byte = [0u8; 1];
        while buf.len() < 16 * 1024 {
            let n = stream.read(&mut byte).map_err(|e| e.to_string())?;
            if n == 0 {
                return Err("connection closed during handshake".into());
            }
            buf.push(byte[0]);
            if buf.ends_with(b"\r\n\r\n") {
                break;
            }
        }
        let head = String::from_utf8_lossy(&buf);
        if !head.starts_with("HTTP/1.1 101") {
            return Err(format!("handshake rejected: {}", head.lines().next().unwrap_or("")));
        }
        Ok(Ws { stream })
    }

    pub fn send_text(&mut self, text: &str) -> Result<(), String> {
        let payload = text.as_bytes();
        let mut frame = Vec::with_capacity(payload.len() + 14);
        frame.push(0x81); // FIN + text
        let mask: [u8; 4] = [0x37, 0x13, 0x2A, 0x55];
        match payload.len() {
            n if n < 126 => frame.push(0x80 | n as u8),
            n if n <= 0xFFFF => {
                frame.push(0x80 | 126);
                frame.extend_from_slice(&(n as u16).to_be_bytes());
            }
            n => {
                frame.push(0x80 | 127);
                frame.extend_from_slice(&(n as u64).to_be_bytes());
            }
        }
        frame.extend_from_slice(&mask);
        for (i, b) in payload.iter().enumerate() {
            frame.push(b ^ mask[i % 4]);
        }
        self.stream.write_all(&frame).map_err(|e| e.to_string())?;
        self.stream.flush().map_err(|e| e.to_string())
    }

    fn send_pong(&mut self, data: &[u8]) -> Result<(), String> {
        let mut frame = Vec::with_capacity(data.len() + 2);
        frame.push(0x8A); // FIN + pong
        frame.push(data.len() as u8);
        frame.extend_from_slice(data);
        self.stream.write_all(&frame).map_err(|e| e.to_string())
    }

    /// Read the next text frame (handles pings and continuation frames).
    pub fn recv_text(&mut self) -> Result<String, String> {
        loop {
            let (opcode, payload) = self.read_frame()?;
            match opcode {
                0x1 => return Ok(String::from_utf8_lossy(&payload).into_owned()),
                0x9 => self.send_pong(&payload)?,
                0x8 => return Err("server closed the connection".into()),
                _ => {}
            }
        }
    }

    fn read_frame(&mut self) -> Result<(u8, Vec<u8>), String> {
        let mut hdr = [0u8; 2];
        self.stream
            .read_exact(&mut hdr)
            .map_err(|e| format!("frame header: {e}"))?;
        let opcode = hdr[0] & 0x0F;
        let mut len = (hdr[1] & 0x7F) as u64;
        if len == 126 {
            let mut ext = [0u8; 2];
            self.stream.read_exact(&mut ext).map_err(|e| e.to_string())?;
            len = u16::from_be_bytes(ext) as u64;
        } else if len == 127 {
            let mut ext = [0u8; 8];
            self.stream.read_exact(&mut ext).map_err(|e| e.to_string())?;
            len = u64::from_be_bytes(ext);
        }
        if len > 64 * 1024 * 1024 {
            return Err("frame too large".into());
        }
        let mut payload = vec![0u8; len as usize];
        self.stream.read_exact(&mut payload).map_err(|e| e.to_string())?;
        Ok((opcode, payload))
    }
}
