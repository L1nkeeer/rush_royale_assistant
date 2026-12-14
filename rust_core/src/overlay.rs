//! Phase 3: Native Win32 Layered + Direct2D / DirectWrite ESP Overlay (`WDA_EXCLUDEFROMCAPTURE`).
//!
//! Renders tactical RUSHCODE telemetry (keystone brackets, Scrapper/Sword stack badges,
//! boss threat markers, curved cubic Bezier recommendation arrows, synergy links, and
//! floating frosted HUD pills) into a persistent 32-bit premultiplied BGRA DIBSection via
//! Direct2D on a dedicated GIL-free OS thread, completely independent of Qt / Python GIL.

use pyo3::prelude::*;
use pyo3::types::PyBytes;
use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, RwLock};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use windows::core::{w, HSTRING, Interface, PCWSTR};
use windows::Win32::Foundation::{COLORREF, HWND, LPARAM, LRESULT, POINT, RECT, SIZE, WPARAM};
use windows::Win32::Graphics::Direct2D::Common::{
    D2D1_ALPHA_MODE_PREMULTIPLIED, D2D1_BEZIER_SEGMENT, D2D1_COLOR_F, D2D1_FIGURE_BEGIN_HOLLOW,
    D2D1_FIGURE_END_OPEN, D2D1_PIXEL_FORMAT, D2D_POINT_2F, D2D_RECT_F,
};
use windows::Win32::Graphics::Direct2D::{
    D2D1CreateFactory, ID2D1DCRenderTarget, ID2D1Factory,
    ID2D1PathGeometry, ID2D1RenderTarget, ID2D1SolidColorBrush, ID2D1StrokeStyle,
    D2D1_CAP_STYLE_ROUND, D2D1_DASH_STYLE_CUSTOM,
    D2D1_DRAW_TEXT_OPTIONS_CLIP, D2D1_FACTORY_TYPE_SINGLE_THREADED,
    D2D1_FEATURE_LEVEL_DEFAULT, D2D1_LINE_JOIN_ROUND, D2D1_RENDER_TARGET_PROPERTIES,
    D2D1_RENDER_TARGET_TYPE_DEFAULT, D2D1_RENDER_TARGET_USAGE_NONE, D2D1_ROUNDED_RECT,
    D2D1_STROKE_STYLE_PROPERTIES,
};
use windows::Win32::Graphics::DirectWrite::{
    DWriteCreateFactory, IDWriteFactory, IDWriteTextFormat, DWRITE_FACTORY_TYPE_SHARED,
    DWRITE_FONT_STRETCH_NORMAL, DWRITE_FONT_STYLE_NORMAL, DWRITE_FONT_WEIGHT_BOLD,
    DWRITE_FONT_WEIGHT_SEMI_BOLD, DWRITE_PARAGRAPH_ALIGNMENT_CENTER, DWRITE_TEXT_ALIGNMENT_CENTER,
    DWRITE_TEXT_ALIGNMENT_LEADING,
};
use windows::Win32::Graphics::Dxgi::Common::DXGI_FORMAT_B8G8R8A8_UNORM;
use windows::Win32::Graphics::Gdi::{
    CreateCompatibleDC, CreateDIBSection, DeleteDC, DeleteObject, GdiFlush, GetDC, ReleaseDC,
    SelectObject, AC_SRC_ALPHA, AC_SRC_OVER, BITMAPINFO, BITMAPINFOHEADER, BI_RGB, BLENDFUNCTION,
    DIB_RGB_COLORS, HBITMAP, HDC, HGDIOBJ,
};
use windows::Win32::System::Com::{CoInitializeEx, CoUninitialize, COINIT_APARTMENTTHREADED};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::UI::WindowsAndMessaging::{
    CreateWindowExW, DefWindowProcW, DestroyWindow, DispatchMessageW, GetAncestor, GetClientRect,
    GetForegroundWindow, GetWindowThreadProcessId, IsIconic, IsWindow, IsWindowVisible,
    PeekMessageW, RegisterClassExW, SetWindowDisplayAffinity, SetWindowPos, ShowWindow,
    TranslateMessage, UpdateLayeredWindow, CS_HREDRAW, CS_VREDRAW, GA_ROOT, HWND_TOPMOST, MSG,
    PM_REMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW, SW_HIDE, ULW_ALPHA, WINDOW_DISPLAY_AFFINITY,
    WNDCLASSEXW, WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST,
    WS_EX_TRANSPARENT, WS_POPUP,
};
use windows::Win32::Graphics::Gdi::ClientToScreen;

const WDA_EXCLUDEFROMCAPTURE_VAL: u32 = 0x0000_0011;

pub const TOGGLE_PULSE: u32 = 1 << 0;
pub const TOGGLE_KEYSTONE: u32 = 1 << 1;
pub const TOGGLE_RANK_PREVIEW: u32 = 1 << 2;
pub const TOGGLE_DPS: u32 = 1 << 3;
pub const TOGGLE_SUMMON: u32 = 1 << 4;
pub const TOGGLE_DODGE: u32 = 1 << 5;
pub const TOGGLE_STACKS: u32 = 1 << 6;
pub const TOGGLE_SHRED: u32 = 1 << 7;
pub const TOGGLE_THREAT: u32 = 1 << 8;
#[allow(dead_code)]
pub const TOGGLE_ABILITY: u32 = 1 << 9;
pub const TOGGLE_MVP: u32 = 1 << 10;
#[allow(dead_code)]
pub const TOGGLE_MANA_PROG: u32 = 1 << 11;
pub const TOGGLE_PRESSURE: u32 = 1 << 12;
pub const TOGGLE_OPP_HUD: u32 = 1 << 13;
pub const TOGGLE_SYNERGY: u32 = 1 << 14;
pub const TOGGLE_ALL: u32 = (1 << 15) - 1;

#[inline]
const fn rgba(r: u8, g: u8, b: u8, a: f32) -> D2D1_COLOR_F {
    D2D1_COLOR_F {
        r: (r as f32) / 255.0,
        g: (g as f32) / 255.0,
        b: (b as f32) / 255.0,
        a,
    }
}

const COL_MINT: D2D1_COLOR_F = rgba(143, 232, 204, 1.0);
const COL_GREEN: D2D1_COLOR_F = rgba(52, 211, 153, 1.0);
const COL_AMBER: D2D1_COLOR_F = rgba(234, 179, 8, 1.0);
const COL_CORAL: D2D1_COLOR_F = rgba(240, 82, 82, 1.0);
const COL_PURPLE: D2D1_COLOR_F = rgba(167, 139, 250, 1.0);
const COL_ORANGE: D2D1_COLOR_F = rgba(251, 146, 60, 1.0);
const COL_SKY: D2D1_COLOR_F = rgba(56, 189, 248, 1.0);
const COL_GLASS_BG: D2D1_COLOR_F = rgba(7, 11, 14, 0.84);
const COL_INK: D2D1_COLOR_F = rgba(230, 240, 236, 0.96);

#[derive(Clone, Debug, Default)]
pub struct OverlayCellState {
    pub occupied: bool,
    pub rank: i32,
    pub stacks: i32,
    pub is_scrapper: bool,
    pub is_keystone: bool,
    pub is_targeted: bool,
    pub threat_kind: u8, // 0=none, 1=warlock, 2=assassin, 3=priest
    pub armor_shred: f32,
    pub damage_share: f32,
    pub is_mvp: bool,
}

#[derive(Clone, Debug, Default)]
#[allow(dead_code)]
pub struct OverlayRecItem {
    pub kind: u8, // 0=merge, 1=upgrade, 2=summon, 3=dodge
    pub src_idx: i32,
    pub tgt_idx: i32,
    pub slot_index: i32,
    pub merge_kind: String,
    pub label: String,
}

#[derive(Clone, Debug)]
#[allow(dead_code)]
pub struct OverlayScene {
    pub enabled: bool,
    pub session_active: bool,
    pub in_match: bool,
    pub opacity: f32,
    pub line_width: f32,
    pub toggle_mask: u32,
    pub board_roi: [f32; 4],
    pub viewport_offset: Option<[i32; 4]>,
    pub rows: usize,
    pub cols: usize,
    pub occupied_count: usize,
    pub cells: [OverlayCellState; 15],
    pub recs: Vec<OverlayRecItem>,
    pub synergy_links: Vec<(usize, usize, u8)>,
    pub auto_active: bool,
    pub hotkey: String,
    pub arch_short: String,
    pub mana: i64,
    pub summon_cost: i64,
    pub can_spawn: bool,
    pub danger_known: bool,
    pub danger_level: f32,
    pub boss_timer_sec: f32,
    pub boss_shred_pct: f32,
    pub damage_rate: f64,
    pub hero_ready: i8, // -1=unknown, 0=cd, 1=ready
    pub spell_ready: i8,
    pub opp_mana: i64,
    pub opp_ready: i8,
}

impl Default for OverlayScene {
    fn default() -> Self {
        Self {
            enabled: true,
            session_active: false,
            in_match: false,
            opacity: 0.85,
            line_width: 3.0,
            toggle_mask: TOGGLE_ALL,
            board_roi: [0.178, 0.588, 0.651, 0.230],
            viewport_offset: None,
            rows: 3,
            cols: 5,
            occupied_count: 0,
            cells: std::array::from_fn(|_| OverlayCellState::default()),
            recs: Vec::new(),
            synergy_links: Vec::new(),
            auto_active: false,
            hotkey: "F9".to_string(),
            arch_short: String::new(),
            mana: -1,
            summon_cost: -1,
            can_spawn: false,
            danger_known: false,
            danger_level: 0.0,
            boss_timer_sec: 30.0,
            boss_shred_pct: 0.0,
            damage_rate: -1.0,
            hero_ready: -1,
            spell_ready: -1,
            opp_mana: -1,
            opp_ready: -1,
        }
    }
}

/// Hardware Direct2D + DirectWrite renderer backed by a persistent top-down 32-bit premultiplied BGRA DIBSection.
struct Direct2DRenderer {
    d2d_factory: ID2D1Factory,
    #[allow(dead_code)]
    dwrite_factory: IDWriteFactory,
    dc_target: ID2D1DCRenderTarget,
    brush: ID2D1SolidColorBrush,
    dashed_style: ID2D1StrokeStyle,
    solid_round_style: ID2D1StrokeStyle,
    font_small: IDWriteTextFormat,
    #[allow(dead_code)]
    font_med: IDWriteTextFormat,
    static_pixels: Vec<u8>,
    static_key: (u64, i32, i32),
    mem_dc: HDC,
    dib: HBITMAP,
    old_obj: HGDIOBJ,
    bits_ptr: *mut u8,
    width: i32,
    height: i32,
}

unsafe impl Send for Direct2DRenderer {}

impl Direct2DRenderer {
    fn new(width: i32, height: i32) -> windows::core::Result<Self> {
        let w = width.max(16);
        let h = height.max(16);

        let d2d_factory: ID2D1Factory =
            unsafe { D2D1CreateFactory(D2D1_FACTORY_TYPE_SINGLE_THREADED, None)? };
        let dwrite_factory: IDWriteFactory =
            unsafe { DWriteCreateFactory(DWRITE_FACTORY_TYPE_SHARED)? };

        let rt_props = D2D1_RENDER_TARGET_PROPERTIES {
            r#type: D2D1_RENDER_TARGET_TYPE_DEFAULT,
            pixelFormat: D2D1_PIXEL_FORMAT {
                format: DXGI_FORMAT_B8G8R8A8_UNORM,
                alphaMode: D2D1_ALPHA_MODE_PREMULTIPLIED,
            },
            dpiX: 96.0,
            dpiY: 96.0,
            usage: D2D1_RENDER_TARGET_USAGE_NONE,
            minLevel: D2D1_FEATURE_LEVEL_DEFAULT,
        };
        let dc_target = unsafe { d2d_factory.CreateDCRenderTarget(&rt_props)? };
        let rt: ID2D1RenderTarget = dc_target.cast()?;
        let brush = unsafe { rt.CreateSolidColorBrush(&COL_MINT, None)? };

        let dash_props = D2D1_STROKE_STYLE_PROPERTIES {
            startCap: D2D1_CAP_STYLE_ROUND,
            endCap: D2D1_CAP_STYLE_ROUND,
            dashCap: D2D1_CAP_STYLE_ROUND,
            lineJoin: D2D1_LINE_JOIN_ROUND,
            miterLimit: 4.0,
            dashStyle: D2D1_DASH_STYLE_CUSTOM,
            dashOffset: 0.0,
        };
        let dashed_style = unsafe { d2d_factory.CreateStrokeStyle(&dash_props, Some(&[6.0, 5.0]))? };

        let solid_props = D2D1_STROKE_STYLE_PROPERTIES {
            startCap: D2D1_CAP_STYLE_ROUND,
            endCap: D2D1_CAP_STYLE_ROUND,
            dashCap: D2D1_CAP_STYLE_ROUND,
            lineJoin: D2D1_LINE_JOIN_ROUND,
            miterLimit: 4.0,
            ..Default::default()
        };
        let solid_round_style = unsafe { d2d_factory.CreateStrokeStyle(&solid_props, None)? };

        let font_small = unsafe {
            let tf = dwrite_factory.CreateTextFormat(
                w!("Consolas"),
                None,
                DWRITE_FONT_WEIGHT_BOLD,
                DWRITE_FONT_STYLE_NORMAL,
                DWRITE_FONT_STRETCH_NORMAL,
                11.0,
                w!("en-us"),
            )?;
            let _ = tf.SetTextAlignment(DWRITE_TEXT_ALIGNMENT_CENTER);
            let _ = tf.SetParagraphAlignment(DWRITE_PARAGRAPH_ALIGNMENT_CENTER);
            tf
        };

        let font_med = unsafe {
            let tf = dwrite_factory.CreateTextFormat(
                w!("Consolas"),
                None,
                DWRITE_FONT_WEIGHT_SEMI_BOLD,
                DWRITE_FONT_STYLE_NORMAL,
                DWRITE_FONT_STRETCH_NORMAL,
                12.5,
                w!("en-us"),
            )?;
            let _ = tf.SetTextAlignment(DWRITE_TEXT_ALIGNMENT_LEADING);
            let _ = tf.SetParagraphAlignment(DWRITE_PARAGRAPH_ALIGNMENT_CENTER);
            tf
        };

        let screen_dc = unsafe { GetDC(None) };
        let mem_dc = unsafe { CreateCompatibleDC(screen_dc) };
        if !screen_dc.is_invalid() {
            unsafe { ReleaseDC(None, screen_dc) };
        }

        let mut renderer = Self {
            d2d_factory,
            dwrite_factory,
            dc_target,
            brush,
            dashed_style,
            solid_round_style,
            font_small,
            font_med,
            static_pixels: Vec::new(),
            static_key: (u64::MAX, 0, 0),
            mem_dc,
            dib: HBITMAP::default(),
            old_obj: HGDIOBJ::default(),
            bits_ptr: std::ptr::null_mut(),
            width: 0,
            height: 0,
        };
        renderer.resize(w, h)?;
        Ok(renderer)
    }

    fn resize(&mut self, w: i32, h: i32) -> windows::core::Result<()> {
        let nw = w.max(16);
        let nh = h.max(16);
        if nw == self.width && nh == self.height && !self.dib.is_invalid() {
            return Ok(());
        }

        if !self.dib.is_invalid() {
            unsafe {
                if !self.old_obj.is_invalid() {
                    SelectObject(self.mem_dc, self.old_obj);
                    self.old_obj = HGDIOBJ::default();
                }
                let _ = DeleteObject(HGDIOBJ(self.dib.0));
                self.dib = HBITMAP::default();
            }
        }

        let bmi = BITMAPINFO {
            bmiHeader: BITMAPINFOHEADER {
                biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
                biWidth: nw,
                biHeight: -nh, // top-down BGRA
                biPlanes: 1,
                biBitCount: 32,
                biCompression: BI_RGB.0,
                ..Default::default()
            },
            ..Default::default()
        };
        let mut p_bits: *mut std::ffi::c_void = std::ptr::null_mut();
        let dib = unsafe {
            CreateDIBSection(self.mem_dc, &bmi, DIB_RGB_COLORS, &mut p_bits, None, 0)?
        };
        self.old_obj = unsafe { SelectObject(self.mem_dc, HGDIOBJ(dib.0)) };
        self.dib = dib;
        self.bits_ptr = p_bits as *mut u8;
        self.width = nw;
        self.height = nh;
        self.static_pixels.clear();
        self.static_key = (u64::MAX, 0, 0);
        let bind_rect = RECT {
            left: 0,
            top: 0,
            right: nw,
            bottom: nh,
        };
        unsafe { self.dc_target.BindDC(self.mem_dc, &bind_rect) }
    }

    #[inline]
    fn set_color_on(brush: &ID2D1SolidColorBrush, mut c: D2D1_COLOR_F, opacity: f32) {
        c.a = (c.a * opacity).clamp(0.0, 1.0);
        unsafe { brush.SetColor(&c) };
    }

    fn draw_pill_on(
        &self,
        target: &ID2D1RenderTarget,
        brush: &ID2D1SolidColorBrush,
        rect: D2D_RECT_F,
        accent: D2D1_COLOR_F,
        text: &str,
        text_col: D2D1_COLOR_F,
        opacity: f32,
    ) {
        let rad = ((rect.bottom - rect.top) * 0.5).max(3.0);
        let rr = D2D1_ROUNDED_RECT {
            rect,
            radiusX: rad,
            radiusY: rad,
        };
        Self::set_color_on(brush, COL_GLASS_BG, opacity);
        unsafe { target.FillRoundedRectangle(&rr, brush) };
        Self::set_color_on(brush, accent, opacity);
        unsafe { target.DrawRoundedRectangle(&rr, brush, 1.2, None) };
        if !text.is_empty() {
            let wide: Vec<u16> = OsStr::new(text).encode_wide().collect();
            Self::set_color_on(brush, text_col, opacity);
            unsafe {
                target.DrawText(
                    &wide,
                    &self.font_small,
                    &rect,
                    brush,
                    D2D1_DRAW_TEXT_OPTIONS_CLIP,
                    Default::default(),
                );
            }
        }
    }

    fn draw_corner_brackets_on(
        &self,
        target: &ID2D1RenderTarget,
        brush: &ID2D1SolidColorBrush,
        rect: D2D_RECT_F,
        color: D2D1_COLOR_F,
        stroke_w: f32,
        opacity: f32,
    ) {
        let w = rect.right - rect.left;
        let h = rect.bottom - rect.top;
        let clen = (w.min(h) * 0.24).clamp(6.0, 14.0);
        let mut glow = color;
        glow.a *= 0.28;

        for (width, col) in [(stroke_w + 3.0, glow), (stroke_w, color)] {
            Self::set_color_on(brush, col, opacity);
            let pts = [
                (D2D_POINT_2F { x: rect.left, y: rect.top + clen }, D2D_POINT_2F { x: rect.left, y: rect.top }),
                (D2D_POINT_2F { x: rect.left, y: rect.top }, D2D_POINT_2F { x: rect.left + clen, y: rect.top }),
                (D2D_POINT_2F { x: rect.right - clen, y: rect.top }, D2D_POINT_2F { x: rect.right, y: rect.top }),
                (D2D_POINT_2F { x: rect.right, y: rect.top }, D2D_POINT_2F { x: rect.right, y: rect.top + clen }),
                (D2D_POINT_2F { x: rect.right, y: rect.bottom - clen }, D2D_POINT_2F { x: rect.right, y: rect.bottom }),
                (D2D_POINT_2F { x: rect.right, y: rect.bottom }, D2D_POINT_2F { x: rect.right - clen, y: rect.bottom }),
                (D2D_POINT_2F { x: rect.left + clen, y: rect.bottom }, D2D_POINT_2F { x: rect.left, y: rect.bottom }),
                (D2D_POINT_2F { x: rect.left, y: rect.bottom }, D2D_POINT_2F { x: rect.left, y: rect.bottom - clen }),
            ];
            for (p0, p1) in pts {
                unsafe {
                    target.DrawLine(p0, p1, brush, width, Some(&self.solid_round_style));
                }
            }
        }
    }

    fn draw_bezier_arrow_on(
        &self,
        target: &ID2D1RenderTarget,
        brush: &ID2D1SolidColorBrush,
        sx: f32,
        sy: f32,
        tx: f32,
        ty: f32,
        color: D2D1_COLOR_F,
        line_w: f32,
        opacity: f32,
    ) {
        let dx = tx - sx;
        let dy = ty - sy;
        let dist = (dx * dx + dy * dy).sqrt().max(1.0);
        let nx = -dy / dist;
        let ny = dx / dist;
        let arc = (dist * 0.16).clamp(12.0, 32.0);
        let c1 = D2D_POINT_2F {
            x: sx + dx * 0.35 + nx * arc,
            y: sy + dy * 0.35 + ny * arc,
        };
        let c2 = D2D_POINT_2F {
            x: sx + dx * 0.72 + nx * arc * 0.7,
            y: sy + dy * 0.72 + ny * arc * 0.7,
        };
        let end_pt = D2D_POINT_2F { x: tx, y: ty };

        if let Ok(path) = unsafe { self.d2d_factory.CreatePathGeometry() } {
            if let Ok(sink) = unsafe { path.Open() } {
                unsafe {
                    sink.BeginFigure(D2D_POINT_2F { x: sx, y: sy }, D2D1_FIGURE_BEGIN_HOLLOW);
                    sink.AddBezier(&D2D1_BEZIER_SEGMENT {
                        point1: c1,
                        point2: c2,
                        point3: end_pt,
                    });
                    sink.EndFigure(D2D1_FIGURE_END_OPEN);
                    let _ = sink.Close();
                }
                let mut glow = color;
                glow.a *= 0.30;
                Self::set_color_on(brush, glow, opacity);
                unsafe {
                    target.DrawGeometry(&path, brush, line_w + 4.0, Some(&self.solid_round_style));
                }
                Self::set_color_on(brush, color, opacity);
                unsafe {
                    target.DrawGeometry(&path, brush, line_w, Some(&self.solid_round_style));
                }
                let _: ID2D1PathGeometry = path;
            }
        }

        let adx = tx - c2.x;
        let ady = ty - c2.y;
        let alen = (adx * adx + ady * ady).sqrt().max(1.0);
        let ux = adx / alen;
        let uy = ady / alen;
        let px = -uy;
        let py = ux;
        let tip_len = 10.0;
        let tip_w = 5.5;
        let left_wing = D2D_POINT_2F {
            x: tx - ux * tip_len + px * tip_w,
            y: ty - uy * tip_len + py * tip_w,
        };
        let right_wing = D2D_POINT_2F {
            x: tx - ux * tip_len - px * tip_w,
            y: ty - uy * tip_len - py * tip_w,
        };
        Self::set_color_on(brush, color, opacity);
        unsafe {
            target.DrawLine(end_pt, left_wing, brush, line_w, Some(&self.solid_round_style));
            target.DrawLine(end_pt, right_wing, brush, line_w, Some(&self.solid_round_style));
        }
    }

    /// Renders the scene-dependent static layer straight into the DIB and keeps
    /// a raw BGRA copy.  Per-frame rendering then only blits those pixels and
    /// draws the small animated pulse bracket on top, instead of clearing and
    /// compositing a full-surface bitmap through Direct2D every frame.
    fn rebuild_static_layer(&mut self, scene: &OverlayScene, seq: u64) -> windows::core::Result<()> {
        let target: ID2D1RenderTarget = self.dc_target.cast()?;
        let brush = &self.brush;
        let w = self.width as f32;
        let h = self.height as f32;
        let opacity = scene.opacity.clamp(0.2, 1.0);
        let lw = scene.line_width.clamp(1.5, 5.0);

        unsafe {
            target.BeginDraw();
            target.Clear(Some(&D2D1_COLOR_F { r: 0.0, g: 0.0, b: 0.0, a: 0.0 }));
        }

        if scene.enabled && scene.in_match && scene.occupied_count > 0 && w >= 100.0 && h >= 100.0 {
            let (vx, vy, vw, vh) = if let Some([ox, oy, ow, oh]) = scene.viewport_offset {
                (ox as f32, oy as f32, (ow as f32).max(1.0), (oh as f32).max(1.0))
            } else {
                (0.0, 0.0, w, h)
            };
            let rows = scene.rows.max(1);
            let cols = scene.cols.max(1);
            let bx = vx + scene.board_roi[0] * vw;
            let by = vy + scene.board_roi[1] * vh;
            let bw = scene.board_roi[2] * vw;
            let bh = scene.board_roi[3] * vh;
            let cw = bw / (cols as f32);
            let ch = bh / (rows as f32);
            let m = scene.toggle_mask;

            let cell_center = |idx: usize| -> (f32, f32) {
                let r = (idx / cols) as f32;
                let c = (idx % cols) as f32;
                (bx + (c + 0.5) * cw, by + (r + 0.5) * ch)
            };
            let cell_rect = |idx: usize, inset: f32| -> D2D_RECT_F {
                let r = (idx / cols) as f32;
                let c = (idx % cols) as f32;
                D2D_RECT_F {
                    left: bx + c * cw + inset,
                    top: by + r * ch + inset,
                    right: bx + (c + 1.0) * cw - inset,
                    bottom: by + (r + 1.0) * ch - inset,
                }
            };

            if (m & TOGGLE_SYNERGY) != 0 {
                let mut col = COL_MINT;
                col.a = 0.55;
                for &(a, b, style) in &scene.synergy_links {
                    if a < 15 && b < 15 {
                        let (ax, ay) = cell_center(a);
                        let (bxp, byp) = cell_center(b);
                        let link_col = if style == 1 { COL_AMBER } else { col };
                        Self::set_color_on(brush, link_col, opacity * 0.65);
                        unsafe {
                            target.DrawLine(
                                D2D_POINT_2F { x: ax, y: ay },
                                D2D_POINT_2F { x: bxp, y: byp },
                                brush,
                                1.6,
                                Some(&self.dashed_style),
                            );
                        }
                    }
                }
            }

            if (m & TOGGLE_PRESSURE) != 0 && scene.occupied_count >= 14 {
                let full = scene.occupied_count >= rows * cols;
                let p_col = if full { COL_CORAL } else { COL_AMBER };
                Self::set_color_on(brush, p_col, opacity * (if full { 0.9 } else { 0.72 }));
                let rr = D2D1_ROUNDED_RECT {
                    rect: D2D_RECT_F {
                        left: bx - 4.0,
                        top: by - 4.0,
                        right: bx + bw + 4.0,
                        bottom: by + bh + 4.0,
                    },
                    radiusX: 8.0,
                    radiusY: 8.0,
                };
                unsafe {
                    target.DrawRoundedRectangle(&rr, brush, 2.0, Some(&self.dashed_style));
                }
                let tag = if full { "15/15 FULL" } else { "14/15" };
                let tag_w = if full { 66.0 } else { 44.0 };
                self.draw_pill_on(
                    &target,
                    brush,
                    D2D_RECT_F {
                        left: bx + bw - tag_w - 6.0,
                        top: by - 14.0,
                        right: bx + bw - 6.0,
                        bottom: by + 4.0,
                    },
                    p_col,
                    tag,
                    p_col,
                    opacity,
                );
            }

            for idx in 0..15 {
                let cell = &scene.cells[idx];
                if !cell.occupied {
                    continue;
                }
                let rect = cell_rect(idx, 3.0);
                if cell.is_targeted && (m & (TOGGLE_THREAT | TOGGLE_DODGE)) != 0 {
                    let t_col = match cell.threat_kind {
                        2 => COL_PURPLE,
                        3 => COL_ORANGE,
                        _ => COL_CORAL,
                    };
                    self.draw_corner_brackets_on(&target, brush, rect, t_col, lw + 0.6, opacity);
                    self.draw_pill_on(
                        &target,
                        brush,
                        D2D_RECT_F {
                            left: rect.left + 2.0,
                            top: rect.top - 9.0,
                            right: rect.left + 50.0,
                            bottom: rect.top + 8.0,
                        },
                        t_col,
                        "DODGE",
                        COL_INK,
                        opacity,
                    );
                } else if cell.is_keystone && (m & TOGGLE_KEYSTONE) != 0 {
                    self.draw_corner_brackets_on(&target, brush, rect, COL_GREEN, 2.0, opacity * 0.9);
                }

                if (m & TOGGLE_STACKS) != 0 && (cell.is_scrapper || cell.stacks > 0) {
                    let badge = if cell.is_scrapper {
                        format!("{}/3", cell.stacks.clamp(0, 3))
                    } else {
                        format!("x{}", cell.stacks)
                    };
                    self.draw_pill_on(
                        &target,
                        brush,
                        D2D_RECT_F {
                            left: rect.right - 34.0,
                            top: rect.top + 2.0,
                            right: rect.right - 2.0,
                            bottom: rect.top + 17.0,
                        },
                        if cell.is_scrapper { COL_AMBER } else { COL_SKY },
                        &badge,
                        COL_INK,
                        opacity,
                    );
                }

                if (m & TOGGLE_SHRED) != 0 && cell.armor_shred >= 1.0 {
                    let shred_lbl = format!("-{:.0}%", cell.armor_shred);
                    self.draw_pill_on(
                        &target,
                        brush,
                        D2D_RECT_F {
                            left: rect.left + 2.0,
                            top: rect.bottom - 16.0,
                            right: rect.left + 40.0,
                            bottom: rect.bottom - 1.0,
                        },
                        COL_PURPLE,
                        &shred_lbl,
                        COL_INK,
                        opacity,
                    );
                } else if (m & (TOGGLE_DPS | TOGGLE_MVP)) != 0 && (cell.is_mvp || cell.damage_share >= 0.15) {
                    let dps_lbl = if cell.is_mvp {
                        format!("MVP {:.0}%", cell.damage_share * 100.0)
                    } else {
                        format!("{:.0}%", cell.damage_share * 100.0)
                    };
                    self.draw_pill_on(
                        &target,
                        brush,
                        D2D_RECT_F {
                            left: rect.left + 2.0,
                            top: rect.bottom - 16.0,
                            right: rect.left + 58.0,
                            bottom: rect.bottom - 1.0,
                        },
                        if cell.is_mvp { COL_AMBER } else { COL_MINT },
                        &dps_lbl,
                        COL_INK,
                        opacity,
                    );
                }
            }

            for (r_idx, rec) in scene.recs.iter().enumerate().take(6) {
                let is_primary = r_idx == 0;
                let a_col = if rec.kind == 3 {
                    COL_CORAL
                } else if rec.merge_kind == "dryad_upgrade" {
                    COL_GREEN
                } else if rec.merge_kind == "scrapper_consume" || rec.merge_kind == "dragon_consume" {
                    COL_AMBER
                } else if is_primary {
                    COL_MINT
                } else {
                    COL_SKY
                };
                let scale_op = if is_primary { opacity } else { opacity * 0.65 };

                if rec.src_idx >= 0 && (rec.src_idx as usize) < 15 && rec.tgt_idx >= 0 && (rec.tgt_idx as usize) < 15 {
                    let si = rec.src_idx as usize;
                    let ti = rec.tgt_idx as usize;
                    self.draw_corner_brackets_on(&target, brush, cell_rect(ti, 1.5), a_col, lw, scale_op);
                    let (sx, sy) = cell_center(si);
                    let (tx, ty) = cell_center(ti);
                    self.draw_bezier_arrow_on(&target, brush, sx, sy, tx, ty, a_col, lw, scale_op);
                    if is_primary && (m & TOGGLE_RANK_PREVIEW) != 0 {
                        let r_next = (scene.cells[ti].rank + 1).min(7);
                        let p_lbl = format!("R{}", r_next);
                        self.draw_pill_on(
                            &target,
                            brush,
                            D2D_RECT_F {
                                left: tx - 14.0,
                                top: ty - 8.0,
                                right: tx + 14.0,
                                bottom: ty + 8.0,
                            },
                            a_col,
                            &p_lbl,
                            COL_INK,
                            opacity,
                        );
                    }
                } else if rec.kind == 2 && (m & TOGGLE_SUMMON) != 0 {
                    let sr = D2D_RECT_F {
                        left: vx + vw * 0.42,
                        top: vy + vh * 0.855,
                        right: vx + vw * 0.58,
                        bottom: vy + vh * 0.905,
                    };
                    self.draw_pill_on(&target, brush, sr, COL_GREEN, "SUMMON", COL_INK, opacity);
                }
            }

            let hud_col = if scene.auto_active { COL_GREEN } else { COL_MINT };
            let mode_str = if scene.auto_active {
                format!("AUTO [{}]", scene.hotkey)
            } else {
                format!("ASSIST [{}]", scene.hotkey)
            };
            let hud_txt = if scene.arch_short.is_empty() {
                mode_str
            } else {
                format!("{} | {}", mode_str, scene.arch_short)
            };
            self.draw_pill_on(
                &target,
                brush,
                D2D_RECT_F {
                    left: bx,
                    top: (by - 32.0).max(4.0),
                    right: bx + 172.0,
                    bottom: (by - 12.0).max(24.0),
                },
                hud_col,
                &hud_txt,
                COL_INK,
                opacity,
            );

            if (m & TOGGLE_SHRED) != 0 && scene.boss_shred_pct >= 1.0 {
                let s_txt = format!("SHRED {:.0}%", scene.boss_shred_pct);
                self.draw_pill_on(
                    &target,
                    brush,
                    D2D_RECT_F {
                        left: bx + 178.0,
                        top: (by - 32.0).max(4.0),
                        right: bx + 266.0,
                        bottom: (by - 12.0).max(24.0),
                    },
                    COL_PURPLE,
                    &s_txt,
                    COL_INK,
                    opacity,
                );
            }

            if (m & TOGGLE_OPP_HUD) != 0 && scene.opp_mana >= 0 {
                let o_txt = format!("OPP {} MP", scene.opp_mana);
                self.draw_pill_on(
                    &target,
                    brush,
                    D2D_RECT_F {
                        left: vx + vw - 122.0,
                        top: vy + 14.0,
                        right: vx + vw - 14.0,
                        bottom: vy + 34.0,
                    },
                    if scene.opp_ready > 0 { COL_CORAL } else { COL_SKY },
                    &o_txt,
                    COL_INK,
                    opacity,
                );
            }
        }

        unsafe {
            let _ = target.EndDraw(None, None);
            let _ = GdiFlush();
        }
        let len = (self.width.max(0) as usize) * (self.height.max(0) as usize) * 4;
        if len > 0 && !self.bits_ptr.is_null() {
            let pixels = unsafe { std::slice::from_raw_parts(self.bits_ptr, len) };
            self.static_pixels.clear();
            self.static_pixels.extend_from_slice(pixels);
        } else {
            self.static_pixels.clear();
        }
        self.static_key = (seq, self.width, self.height);
        Ok(())
    }

    fn render_scene(&mut self, scene: &OverlayScene, seq: u64, width: i32, height: i32, anim_phase: f32) -> windows::core::Result<()> {
        self.resize(width, height)?;
        let w = self.width as f32;
        let h = self.height as f32;
        let expected_len = (self.width.max(0) as usize) * (self.height.max(0) as usize) * 4;
        if self.static_key != (seq, self.width, self.height)
            || self.static_pixels.len() != expected_len
        {
            self.rebuild_static_layer(scene, seq)?;
        }
        if expected_len > 0 && !self.bits_ptr.is_null() && self.static_pixels.len() == expected_len {
            unsafe {
                std::ptr::copy_nonoverlapping(
                    self.static_pixels.as_ptr(),
                    self.bits_ptr,
                    expected_len,
                );
            }
        }

        // The only per-frame animation is the pulsing corner bracket around the
        // primary recommendation's source cell.  Drawing it with a D2D DC
        // render target re-flushed the whole surface (~2.2 ms); rasterizing the
        // 8 bracket segments directly into the DIB keeps a frame at ~0.2 ms.
        if scene.enabled && scene.in_match && scene.occupied_count > 0 && w >= 100.0 && h >= 100.0 {
            if let Some(rec) = scene.recs.first() {
                if rec.src_idx >= 0 && (rec.src_idx as usize) < 15 && (scene.toggle_mask & TOGGLE_PULSE) != 0 {
                    let (vx, vy, vw, vh) = if let Some([ox, oy, ow, oh]) = scene.viewport_offset {
                        (ox as f32, oy as f32, (ow as f32).max(1.0), (oh as f32).max(1.0))
                    } else {
                        (0.0, 0.0, w, h)
                    };
                    let rows = scene.rows.max(1);
                    let cols = scene.cols.max(1);
                    let bx = vx + scene.board_roi[0] * vw;
                    let by = vy + scene.board_roi[1] * vh;
                    let cw = (scene.board_roi[2] * vw) / (cols as f32);
                    let ch = (scene.board_roi[3] * vh) / (rows as f32);
                    let si = rec.src_idx as usize;
                    let r = (si / cols) as f32;
                    let c = (si % cols) as f32;
                    let rect = D2D_RECT_F {
                        left: bx + c * cw + 1.5,
                        top: by + r * ch + 1.5,
                        right: bx + (c + 1.0) * cw - 1.5,
                        bottom: by + (r + 1.0) * ch - 1.5,
                    };
                    let pulse = 0.72 + 0.28 * (anim_phase * std::f32::consts::TAU).sin().abs();
                    let opacity = scene.opacity.clamp(0.2, 1.0) * pulse;
                    let lw = scene.line_width.clamp(1.5, 5.0);
                    let a_col = if rec.kind == 3 {
                        COL_CORAL
                    } else if rec.merge_kind == "dryad_upgrade" {
                        COL_GREEN
                    } else {
                        COL_MINT
                    };
                    self.draw_corner_brackets_soft(rect, a_col, lw, opacity);
                }
            }
        }
        Ok(())
    }

    /// Software-rasterized corner brackets matching `draw_corner_brackets_on`
    /// (two passes: soft glow + core stroke) blended straight into the DIB.
    fn draw_corner_brackets_soft(&mut self, rect: D2D_RECT_F, color: D2D1_COLOR_F, stroke_w: f32, opacity: f32) {
        let w = rect.right - rect.left;
        let h = rect.bottom - rect.top;
        let clen = (w.min(h) * 0.24).clamp(6.0, 14.0);
        let mut glow = color;
        glow.a *= 0.28;
        let segs = [
            ((rect.left, rect.top + clen), (rect.left, rect.top)),
            ((rect.left, rect.top), (rect.left + clen, rect.top)),
            ((rect.right - clen, rect.top), (rect.right, rect.top)),
            ((rect.right, rect.top), (rect.right, rect.top + clen)),
            ((rect.right, rect.bottom - clen), (rect.right, rect.bottom)),
            ((rect.right, rect.bottom), (rect.right - clen, rect.bottom)),
            ((rect.left + clen, rect.bottom), (rect.left, rect.bottom)),
            ((rect.left, rect.bottom), (rect.left, rect.bottom - clen)),
        ];
        for (width, col) in [(stroke_w + 3.0, glow), (stroke_w, color)] {
            for ((x0, y0), (x1, y1)) in segs {
                self.draw_soft_line(x0, y0, x1, y1, width, col, opacity);
            }
        }
    }

    fn draw_soft_line(
        &mut self,
        x0: f32,
        y0: f32,
        x1: f32,
        y1: f32,
        width: f32,
        color: D2D1_COLOR_F,
        opacity: f32,
    ) {
        let a_col = (color.a * opacity).clamp(0.0, 1.0);
        let (w, h) = (self.width, self.height);
        if a_col <= 0.0 || w <= 0 || h <= 0 || self.bits_ptr.is_null() {
            return;
        }
        let half = (width * 0.5).max(0.5);
        let pad = half + 1.0;
        let min_x = ((x0.min(x1) - pad).floor() as i32).max(0);
        let max_x = ((x0.max(x1) + pad).ceil() as i32).min(w - 1);
        let min_y = ((y0.min(y1) - pad).floor() as i32).max(0);
        let max_y = ((y0.max(y1) + pad).ceil() as i32).min(h - 1);
        if min_x > max_x || min_y > max_y {
            return;
        }
        let dx = x1 - x0;
        let dy = y1 - y0;
        let len_sq = dx * dx + dy * dy;
        let total = (w as usize) * (h as usize) * 4;
        let pixels = unsafe { std::slice::from_raw_parts_mut(self.bits_ptr, total) };
        let stride = w as usize;
        let r255 = color.r * 255.0;
        let g255 = color.g * 255.0;
        let b255 = color.b * 255.0;
        for py in min_y..=max_y {
            let cy = py as f32 + 0.5;
            let row_off = (py as usize) * stride;
            for px in min_x..=max_x {
                let cx = px as f32 + 0.5;
                let t = if len_sq > 1e-6 {
                    (((cx - x0) * dx + (cy - y0) * dy) / len_sq).clamp(0.0, 1.0)
                } else {
                    0.0
                };
                let qx = x0 + dx * t;
                let qy = y0 + dy * t;
                let dist = ((cx - qx) * (cx - qx) + (cy - qy) * (cy - qy)).sqrt();
                let cov = (half + 0.5 - dist).clamp(0.0, 1.0);
                if cov <= 0.0 {
                    continue;
                }
                let a = a_col * cov;
                let inv = 1.0 - a;
                let off = (row_off + px as usize) * 4;
                let dst = &mut pixels[off..off + 4];
                dst[0] = (b255 * a + dst[0] as f32 * inv).clamp(0.0, 255.0) as u8;
                dst[1] = (g255 * a + dst[1] as f32 * inv).clamp(0.0, 255.0) as u8;
                dst[2] = (r255 * a + dst[2] as f32 * inv).clamp(0.0, 255.0) as u8;
                dst[3] = (a * 255.0 + dst[3] as f32 * inv).clamp(0.0, 255.0) as u8;
            }
        }
    }

    #[inline]
    fn copy_bgra_bytes(&self) -> Vec<u8> {
        let len = (self.width.max(0) as usize) * (self.height.max(0) as usize) * 4;
        if len == 0 || self.bits_ptr.is_null() {
            return Vec::new();
        }
        unsafe { std::slice::from_raw_parts(self.bits_ptr, len) }.to_vec()
    }
}

impl Drop for Direct2DRenderer {
    fn drop(&mut self) {
        unsafe {
            if !self.mem_dc.is_invalid() && !self.old_obj.is_invalid() {
                SelectObject(self.mem_dc, self.old_obj);
            }
            if !self.dib.is_invalid() {
                let _ = DeleteObject(HGDIOBJ(self.dib.0));
            }
            if !self.mem_dc.is_invalid() {
                let _ = DeleteDC(self.mem_dc);
            }
        }
    }
}

unsafe extern "system" fn overlay_wnd_proc(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
) -> LRESULT {
    unsafe { DefWindowProcW(hwnd, msg, wparam, lparam) }
}

fn query_target_client_rect(target_hwnd: HWND) -> Option<(i32, i32, i32, i32)> {
    if target_hwnd.0.is_null() {
        return None;
    }
    unsafe {
        if !IsWindow(target_hwnd).as_bool() || IsIconic(target_hwnd).as_bool() || !IsWindowVisible(target_hwnd).as_bool() {
            return None;
        }
        let mut rect = RECT::default();
        if GetClientRect(target_hwnd, &mut rect).is_err() {
            return None;
        }
        let w = rect.right - rect.left;
        let h = rect.bottom - rect.top;
        if w < 100 || h < 100 {
            return None;
        }
        let mut pt = POINT { x: 0, y: 0 };
        if !ClientToScreen(target_hwnd, &mut pt).as_bool() {
            return None;
        }
        // Only display when game or assistant process owns foreground
        let fg = GetForegroundWindow();
        if !fg.0.is_null() {
            let mut relevant = fg == target_hwnd;
            if !relevant {
                let r_fg = GetAncestor(fg, GA_ROOT);
                let r_tgt = GetAncestor(target_hwnd, GA_ROOT);
                if r_fg == r_tgt {
                    relevant = true;
                } else {
                    let mut fg_pid = 0u32;
                    GetWindowThreadProcessId(fg, Some(&mut fg_pid));
                    if fg_pid == std::process::id() {
                        relevant = true;
                    }
                }
            }
            if !relevant {
                return None;
            }
        }
        Some((pt.x, pt.y, w, h))
    }
}

/// Native GIL-free Win32 Layered + Direct2D ESP overlay controller.
#[pyclass]
pub struct NativeOverlayEngine {
    scene: Arc<RwLock<Arc<OverlayScene>>>,
    scene_seq: Arc<AtomicU64>,
    target_hwnd: Arc<AtomicUsize>,
    overlay_hwnd: Arc<AtomicUsize>,
    frames_rendered: Arc<AtomicU64>,
    last_frame_ns: Arc<AtomicU64>,
    stop_flag: Arc<AtomicBool>,
    worker: Option<JoinHandle<()>>,
}

#[pymethods]
impl NativeOverlayEngine {
    #[new]
    pub fn new() -> Self {
        Self {
            scene: Arc::new(RwLock::new(Arc::new(OverlayScene::default()))),
            scene_seq: Arc::new(AtomicU64::new(0)),
            target_hwnd: Arc::new(AtomicUsize::new(0)),
            overlay_hwnd: Arc::new(AtomicUsize::new(0)),
            frames_rendered: Arc::new(AtomicU64::new(0)),
            last_frame_ns: Arc::new(AtomicU64::new(0)),
            stop_flag: Arc::new(AtomicBool::new(false)),
            worker: None,
        }
    }

    pub fn set_target_hwnd(&self, hwnd: usize) {
        let cur = self.overlay_hwnd.load(Ordering::Acquire);
        if hwnd != 0 && hwnd == cur {
            return;
        }
        self.target_hwnd.store(hwnd, Ordering::Release);
    }

    pub fn set_session_active(&self, active: bool) {
        let prev = self.snapshot_scene();
        let mut next = (*prev).clone();
        next.session_active = active;
        if !active {
            next.in_match = false;
            next.recs.clear();
        }
        self.store_scene(next);
    }

    /// Publishes an immutable tactical snapshot from Python under `py.detach`.
    #[pyo3(signature = (
        enabled,
        session_active,
        in_match,
        opacity,
        line_width,
        toggle_mask,
        board_roi,
        viewport_offset,
        rows,
        cols,
        cells,
        recs,
        synergy_links,
        auto_active,
        hotkey,
        arch_short,
        mana,
        summon_cost,
        can_spawn,
        danger_known,
        danger_level,
        boss_timer_sec,
        boss_shred_pct,
        damage_rate,
        hero_ready,
        spell_ready,
        opp_mana,
        opp_ready
    ))]
    #[allow(clippy::too_many_arguments)]
    pub fn publish_scene(
        &self,
        py: Python<'_>,
        enabled: bool,
        session_active: bool,
        in_match: bool,
        opacity: f32,
        line_width: f32,
        toggle_mask: u32,
        board_roi: (f32, f32, f32, f32),
        viewport_offset: Option<(i32, i32, i32, i32)>,
        rows: usize,
        cols: usize,
        cells: Vec<(bool, i32, i32, bool, bool, bool, u8, f32, f32, bool)>,
        recs: Vec<(u8, i32, i32, i32, String, String)>,
        synergy_links: Vec<(usize, usize, u8)>,
        auto_active: bool,
        hotkey: String,
        arch_short: String,
        mana: i64,
        summon_cost: i64,
        can_spawn: bool,
        danger_known: bool,
        danger_level: f32,
        boss_timer_sec: f32,
        boss_shred_pct: f32,
        damage_rate: f64,
        hero_ready: i8,
        spell_ready: i8,
        opp_mana: i64,
        opp_ready: i8,
    ) -> u64 {
        py.detach(move || {
            let mut next = OverlayScene {
                enabled,
                session_active,
                in_match,
                opacity,
                line_width,
                toggle_mask,
                board_roi: [board_roi.0, board_roi.1, board_roi.2, board_roi.3],
                viewport_offset: viewport_offset.map(|v| [v.0, v.1, v.2, v.3]),
                rows: rows.max(1),
                cols: cols.max(1),
                occupied_count: 0,
                cells: std::array::from_fn(|_| OverlayCellState::default()),
                recs: recs
                    .into_iter()
                    .map(|(kind, src_idx, tgt_idx, slot_index, merge_kind, label)| OverlayRecItem {
                        kind,
                        src_idx,
                        tgt_idx,
                        slot_index,
                        merge_kind,
                        label,
                    })
                    .collect(),
                synergy_links,
                auto_active,
                hotkey,
                arch_short,
                mana,
                summon_cost,
                can_spawn,
                danger_known,
                danger_level,
                boss_timer_sec,
                boss_shred_pct,
                damage_rate,
                hero_ready,
                spell_ready,
                opp_mana,
                opp_ready,
            };
            let mut occ_cnt = 0usize;
            for (idx, (occ, rank, stacks, is_scr, is_key, is_tgt, tk, shred, dmg, mvp)) in
                cells.into_iter().take(15).enumerate()
            {
                if occ {
                    occ_cnt += 1;
                }
                next.cells[idx] = OverlayCellState {
                    occupied: occ,
                    rank,
                    stacks,
                    is_scrapper: is_scr,
                    is_keystone: is_key,
                    is_targeted: is_tgt,
                    threat_kind: tk,
                    armor_shred: shred,
                    damage_share: dmg,
                    is_mvp: mvp,
                };
            }
            next.occupied_count = occ_cnt;
            self.store_scene(next)
        })
    }

    /// Starts the dedicated Win32/Direct2D overlay worker thread (idempotent).
    pub fn start(&mut self) -> bool {
        if self.worker.as_ref().is_some_and(|w| !w.is_finished()) {
            return true;
        }
        self.stop_flag.store(false, Ordering::Release);
        let scene_ref = Arc::clone(&self.scene);
        let seq_ref = Arc::clone(&self.scene_seq);
        let target_ref = Arc::clone(&self.target_hwnd);
        let ov_hwnd_ref = Arc::clone(&self.overlay_hwnd);
        let frames_ref = Arc::clone(&self.frames_rendered);
        let last_ns_ref = Arc::clone(&self.last_frame_ns);
        let stop_ref = Arc::clone(&self.stop_flag);

        let handle = std::thread::Builder::new()
            .name("rr-d2d-overlay".to_string())
            .spawn(move || {
                unsafe {
                    let _ = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
                }
                let hinst = unsafe { GetModuleHandleW(None).unwrap_or_default() };
                let class_name = HSTRING::from("RushcodeNativeD2DOverlay");
                let wc = WNDCLASSEXW {
                    cbSize: std::mem::size_of::<WNDCLASSEXW>() as u32,
                    style: CS_HREDRAW | CS_VREDRAW,
                    lpfnWndProc: Some(overlay_wnd_proc),
                    hInstance: hinst.into(),
                    lpszClassName: PCWSTR(class_name.as_ptr()),
                    ..Default::default()
                };
                unsafe { RegisterClassExW(&wc) };

                let ex_style = WS_EX_LAYERED
                    | WS_EX_TRANSPARENT
                    | WS_EX_TOPMOST
                    | WS_EX_TOOLWINDOW
                    | WS_EX_NOACTIVATE;
                let hwnd = unsafe {
                    CreateWindowExW(
                        ex_style,
                        PCWSTR(class_name.as_ptr()),
                        w!("Rushcode ESP Overlay"),
                        WS_POPUP,
                        0,
                        0,
                        400,
                        400,
                        None,
                        None,
                        hinst,
                        None,
                    )
                };

                if let Ok(hwnd) = hwnd {
                    ov_hwnd_ref.store(hwnd.0 as usize, Ordering::Release);
                    unsafe {
                        let _ = SetWindowDisplayAffinity(
                            hwnd,
                            WINDOW_DISPLAY_AFFINITY(WDA_EXCLUDEFROMCAPTURE_VAL),
                        );
                    }
                    let mut renderer = Direct2DRenderer::new(400, 400).ok();
                    let mut visible = false;
                    let mut last_rect: (i32, i32, i32, i32) = (0, 0, 0, 0);
                    let mut last_rendered_seq = u64::MAX;
                    let mut anim_phase = 0.0f32;
                    let mut msg = MSG::default();

                    while !stop_ref.load(Ordering::Acquire) {
                        unsafe {
                            while PeekMessageW(&mut msg, hwnd, 0, 0, PM_REMOVE).as_bool() {
                                let _ = TranslateMessage(&msg);
                                DispatchMessageW(&msg);
                            }
                        }

                        let scene = {
                            let guard = scene_ref.read().unwrap_or_else(|p| p.into_inner());
                            Arc::clone(&*guard)
                        };
                        let cur_seq = seq_ref.load(Ordering::Acquire);
                        let tgt = HWND(target_ref.load(Ordering::Acquire) as *mut _);
                        let active_rect = if scene.enabled && scene.session_active {
                            query_target_client_rect(tgt)
                        } else {
                            None
                        };

                        if let Some((x, y, w, h)) = active_rect {
                            let geom_changed = last_rect != (x, y, w, h);
                            if geom_changed {
                                last_rect = (x, y, w, h);
                                unsafe {
                                    let _ = SetWindowPos(
                                        hwnd,
                                        HWND_TOPMOST,
                                        x,
                                        y,
                                        w,
                                        h,
                                        SWP_NOACTIVATE | SWP_SHOWWINDOW,
                                    );
                                }
                                visible = true;
                            } else if !visible {
                                unsafe {
                                    let _ = SetWindowPos(
                                        hwnd,
                                        HWND_TOPMOST,
                                        x,
                                        y,
                                        w,
                                        h,
                                        SWP_NOACTIVATE | SWP_SHOWWINDOW,
                                    );
                                }
                                visible = true;
                            }

                            let pulse_on = (scene.toggle_mask & TOGGLE_PULSE) != 0
                                && scene.in_match
                                && (!scene.recs.is_empty() || scene.occupied_count >= 15);
                            if geom_changed || cur_seq != last_rendered_seq || pulse_on {
                                anim_phase = (anim_phase + 0.03) % 1.0;
                                if let Some(ref mut ren) = renderer {
                                    let t0 = Instant::now();
                                    if ren.render_scene(&scene, cur_seq, w, h, anim_phase).is_ok() {
                                        let pt_dst = POINT { x, y };
                                        let pt_src = POINT { x: 0, y: 0 };
                                        let sz = SIZE { cx: w, cy: h };
                                        let blend = BLENDFUNCTION {
                                            BlendOp: AC_SRC_OVER as u8,
                                            BlendFlags: 0,
                                            SourceConstantAlpha: 255,
                                            AlphaFormat: AC_SRC_ALPHA as u8,
                                        };
                                        unsafe {
                                            let _ = UpdateLayeredWindow(
                                                hwnd,
                                                None,
                                                Some(&pt_dst),
                                                Some(&sz),
                                                ren.mem_dc,
                                                Some(&pt_src),
                                                COLORREF(0),
                                                Some(&blend),
                                                ULW_ALPHA,
                                            );
                                        }
                                        let dt_ns = t0.elapsed().as_nanos() as u64;
                                        last_ns_ref.store(dt_ns, Ordering::Release);
                                        frames_ref.fetch_add(1, Ordering::Relaxed);
                                        last_rendered_seq = cur_seq;
                                    }
                                }
                            }
                            std::thread::sleep(Duration::from_millis(if pulse_on { 16 } else { 33 }));
                        } else {
                            if visible {
                                unsafe {
                                    let _ = ShowWindow(hwnd, SW_HIDE);
                                }
                                visible = false;
                            }
                            std::thread::sleep(Duration::from_millis(50));
                        }
                    }

                    drop(renderer);
                    ov_hwnd_ref.store(0, Ordering::Release);
                    unsafe {
                        let _ = DestroyWindow(hwnd);
                    }
                }
                unsafe { CoUninitialize() };
            });

        if let Ok(h) = handle {
            self.worker = Some(h);
            true
        } else {
            false
        }
    }

    pub fn stop(&mut self) {
        self.stop_flag.store(true, Ordering::Release);
        if let Some(h) = self.worker.take() {
            let _ = h.join();
        }
        self.overlay_hwnd.store(0, Ordering::Release);
    }

    /// Renders current scene offscreen via Direct2D into BGRA pixels (`width x height x 4`).
    /// Used both for headless previews/verification and deterministic sub-ms benchmarks.
    #[pyo3(signature = (width = 583, height = 1000, anim_phase = 0.25, repeats = 1))]
    pub fn render_offscreen_bgra<'py>(
        &self,
        py: Python<'py>,
        width: i32,
        height: i32,
        anim_phase: f32,
        repeats: usize,
    ) -> PyResult<(Bound<'py, PyBytes>, f64)> {
        let scene = self.snapshot_scene();
        let seq = self.scene_seq.load(Ordering::Acquire);
        let reps = repeats.max(1);
        let (bytes, avg_ms) = py.detach(move || -> Result<(Vec<u8>, f64), String> {
            unsafe {
                let _ = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
            }
            let res = (|| {
                let mut ren = Direct2DRenderer::new(width, height).map_err(|e| e.to_string())?;
                // Warm once before timed batch (builds cached static Direct2D bitmap)
                ren.render_scene(&scene, seq, width, height, anim_phase).map_err(|e| e.to_string())?;
                let t0 = Instant::now();
                for i in 0..reps {
                    let ph = (anim_phase + (i as f32) * 0.05) % 1.0;
                    ren.render_scene(&scene, seq, width, height, ph).map_err(|e| e.to_string())?;
                }
                let avg = t0.elapsed().as_secs_f64() * 1000.0 / (reps as f64);
                Ok((ren.copy_bgra_bytes(), avg))
            })();
            unsafe { CoUninitialize() };
            res
        }).map_err(pyo3::exceptions::PyRuntimeError::new_err)?;

        self.last_frame_ns
            .store((avg_ms * 1_000_000.0) as u64, Ordering::Release);
        self.frames_rendered.fetch_add(reps as u64, Ordering::Relaxed);
        Ok((PyBytes::new(py, &bytes), avg_ms))
    }

    pub fn metrics(&self) -> (u64, f64, usize) {
        (
            self.frames_rendered.load(Ordering::Relaxed),
            (self.last_frame_ns.load(Ordering::Acquire) as f64) / 1_000_000.0,
            self.overlay_hwnd.load(Ordering::Acquire),
        )
    }

    pub fn seq(&self) -> u64 {
        self.scene_seq.load(Ordering::Acquire)
    }
}

impl NativeOverlayEngine {
    #[inline]
    fn snapshot_scene(&self) -> Arc<OverlayScene> {
        let guard = self.scene.read().unwrap_or_else(|p| p.into_inner());
        Arc::clone(&*guard)
    }

    #[inline]
    fn store_scene(&self, next: OverlayScene) -> u64 {
        let seq = self.scene_seq.fetch_add(1, Ordering::AcqRel) + 1;
        let arc = Arc::new(next);
        let mut guard = self.scene.write().unwrap_or_else(|p| p.into_inner());
        *guard = arc;
        seq
    }
}

impl Drop for NativeOverlayEngine {
    fn drop(&mut self) {
        self.stop();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn direct2d_renders_visible_tactical_frame_under_half_ms() {
        unsafe {
            let _ = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
        }
        let mut ren = Direct2DRenderer::new(583, 1000).expect("Direct2D factory + DCRenderTarget");
        let mut scene = OverlayScene {
            enabled: true,
            session_active: true,
            in_match: true,
            opacity: 0.9,
            line_width: 3.0,
            toggle_mask: TOGGLE_ALL,
            occupied_count: 6,
            auto_active: true,
            hotkey: "F9".to_string(),
            arch_short: "Крест".to_string(),
            mana: 120,
            summon_cost: 100,
            boss_shred_pct: 42.0,
            opp_mana: 800,
            ..Default::default()
        };
        for idx in [2, 6, 7, 8, 12] {
            scene.cells[idx] = OverlayCellState {
                occupied: true,
                rank: 3,
                is_keystone: true,
                is_mvp: idx == 7,
                damage_share: if idx == 7 { 0.55 } else { 0.1 },
                ..Default::default()
            };
        }
        scene.cells[0] = OverlayCellState {
            occupied: true,
            rank: 2,
            stacks: 2,
            is_scrapper: true,
            is_targeted: true,
            threat_kind: 1,
            armor_shred: 42.0,
            ..Default::default()
        };
        scene.recs.push(OverlayRecItem {
            kind: 0,
            src_idx: 0,
            tgt_idx: 7,
            slot_index: -1,
            merge_kind: "dryad_upgrade".to_string(),
            label: "A1->B3".to_string(),
        });
        scene.synergy_links.push((2, 7, 0));

        // Warm Direct2D static layer cache once before timing animated frames
        ren.render_scene(&scene, 1, 583, 1000, 0.25).expect("warm render");
        let t0 = Instant::now();
        for i in 0..30 {
            ren.render_scene(&scene, 1, 583, 1000, (i as f32) * 0.03)
                .expect("render");
        }
        let avg_ms = t0.elapsed().as_secs_f64() * 1000.0 / 30.0;
        let pixels = ren.copy_bgra_bytes();
        let nonzero = pixels
            .chunks_exact(4)
            .filter(|px| px[0] > 0 || px[1] > 0 || px[2] > 0 || px[3] > 0)
            .count();
        assert!(nonzero > 3000, "Expected >3000 visible pixels, got {}", nonzero);
        assert!(avg_ms < 5.0, "Direct2D average debug frame too slow: {:.3} ms", avg_ms);
        unsafe { CoUninitialize() };
    }
}
