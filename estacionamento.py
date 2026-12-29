"""ParkControl — painel operacional de estacionamento.

Execute com: python estacionamento.py
A interface usa Tkinter e os dados são persistidos no SQLite existente.
"""
from __future__ import annotations

import colorsys
import hashlib
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any

from reports import generate_pdf
from services import ParkingError, ParkingService

BASE_DIR = Path(__file__).resolve().parent

COLORS = {
    "bg": "#0B0E10",
    "sidebar": "#080A0C",
    "panel": "#121619",
    "panel2": "#181E22",
    "panel3": "#20272B",
    "line": "#30393E",
    "muted": "#9AA4A8",
    "text": "#F4F4F0",
    "yellow": "#FFC400",
    "yellow2": "#E7A900",
    "green": "#24C66B",
    "green_dark": "#176E43",
    "red": "#F04444",
    "orange": "#F28B22",
    "blue": "#3C8DE8",
}

# A cor da carroceria é calculada a partir da placa e permanece estável
# enquanto o veículo estiver sendo redesenhado no mapa.


def render_vehicle_art(source: Any, color: str, size: tuple[int, int]) -> Any:
    """Renderiza carro em vista superior, colorindo só a carroceria clara.

    Vidros, pneus, contornos, faróis e lanternas mantêm os detalhes originais.
    A imagem é reduzida com supersampling para evitar serrilhado no mapa.
    """
    from PIL import Image

    width, height = max(1, int(size[0])), max(1, int(size[1]))
    resampling = getattr(Image, "Resampling", Image)
    scale = 4
    artwork = source.resize((width * scale, height * scale), resampling.LANCZOS).convert("RGBA")
    pixels = artwork.load()
    target = tuple(int(color[index:index + 2], 16) for index in (1, 3, 5))
    mix = 0.78

    for y in range(artwork.height):
        for x in range(artwork.width):
            red, green, blue, alpha = pixels[x, y]
            if alpha < 12:
                continue
            luminance = (299 * red + 587 * green + 114 * blue) // 1000
            chroma = max(red, green, blue) - min(red, green, blue)

            # Carroceria branca/prateada: substitui o tom neutro pela cor da placa,
            # preservando as sombras e os brilhos da pintura original.
            # Áreas escuras (vidros/pneus) e peças já coloridas (lanternas) não mudam.
            if luminance >= 88 and chroma <= 62:
                shade = 0.54 + 0.46 * (luminance / 255.0)
                painted = tuple(
                    max(0, min(255, round((target[channel] * shade) * mix + (
                        (red, green, blue)[channel] * (1.0 - mix)
                    ))))
                    for channel in range(3)
                )
                pixels[x, y] = painted + (alpha,)

    return artwork.resize((width, height), resampling.LANCZOS)



class PageRouter:
    """Adaptador pequeno para manter as chamadas select() das operações."""

    def __init__(self, app: "ParkingApp") -> None:
        self.app = app

    def select(self, page: tk.Widget) -> None:
        self.app.show_page(page)


class ParkingApp:
    def __init__(self, root: tk.Tk, db_path: str | Path | None = None) -> None:
        self.root = root
        self.root.title("ParkControl | Gestão de Estacionamento")
        self.root.geometry("1500x900")
        self.root.minsize(1180, 720)
        self.root.configure(bg=COLORS["bg"])
        try:
            self.root.state("zoomed")
        except tk.TclError:
            pass

        self.service = ParkingService(db_path or (BASE_DIR / "estacionamento.db"))
        self.free_vacancies: dict[str, int] = {}
        self.unassigned_records: dict[str, int] = {}
        self.vacancy_rows: dict[str, int] = {}
        self.vacancies_cache: list[dict[str, Any]] = []
        self.records_cache: list[dict[str, Any]] = []
        self.records_by_id: dict[int, dict[str, Any]] = {}
        self.recent_events_cache: list[dict[str, Any]] = []
        self.selected_vacancy_id: int | None = None
        self._map_size: tuple[int, int] | None = None
        self._hero_photo: Any = None
        self._hero_source: Any = None
        self._hero_image_id: int | None = None
        self._icon_source_cache: dict[str, Any] = {}
        self._icon_photo_cache: dict[tuple[str, str, int, int], Any] = {}
        self._clock_job: str | None = None
        self.pages: dict[str, tk.Frame] = {}
        self.nav_buttons: dict[str, tk.Button] = {}
        self.current_page_key = "dashboard"

        self._configure_style()
        self._build_shell()
        self.notebook = PageRouter(self)

        self._build_patio_tab()
        self._build_entry_tab()
        self._build_exit_tab()
        self._build_movements_tab()
        self._build_vacancies_tab()
        self._build_reports_tab()

        self.show_page(self.patio_tab)
        self.refresh_all()
        self._update_clock()

        if self.service.startup_warnings:
            messagebox.showwarning(
                "Atenção aos dados existentes",
                "\n\n".join(self.service.startup_warnings),
                parent=self.root,
            )

        self.root.protocol("WM_DELETE_WINDOW", self.close)

    # ------------------------------------------------------------------
    # Estrutura e identidade visual
    # ------------------------------------------------------------------
    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure("TFrame", background=COLORS["bg"])
        style.configure("Panel.TFrame", background=COLORS["panel"])
        style.configure("TLabel", background=COLORS["bg"], foreground=COLORS["text"], font=("Segoe UI", 9))
        style.configure("Muted.TLabel", background=COLORS["bg"], foreground=COLORS["muted"], font=("Segoe UI", 9))
        style.configure("PageTitle.TLabel", background=COLORS["bg"], foreground=COLORS["text"], font=("Segoe UI Semibold", 22))
        style.configure("Section.TLabel", background=COLORS["panel"], foreground=COLORS["text"], font=("Segoe UI Semibold", 12))
        style.configure("Field.TLabel", background=COLORS["panel"], foreground=COLORS["muted"], font=("Segoe UI", 9))
        style.configure("TButton", font=("Segoe UI Semibold", 9), padding=(12, 8), background=COLORS["panel3"], foreground=COLORS["text"], borderwidth=0)
        style.map("TButton", background=[("active", "#303A40"), ("disabled", "#252B2F")], foreground=[("disabled", "#6E777B")])
        style.configure("Accent.TButton", background=COLORS["yellow"], foreground="#101214", font=("Segoe UI Semibold", 9), padding=(14, 9), borderwidth=0)
        style.map("Accent.TButton", background=[("active", "#FFDA4B"), ("disabled", "#75631F")], foreground=[("disabled", "#252525")])
        style.configure("Dark.TEntry", fieldbackground="#0D1114", foreground=COLORS["text"], insertcolor=COLORS["text"], bordercolor=COLORS["line"], padding=9)
        style.configure("Dark.TCombobox", fieldbackground="#0D1114", background="#0D1114", foreground=COLORS["text"], arrowcolor=COLORS["yellow"], bordercolor=COLORS["line"], padding=8)
        style.map("Dark.TCombobox", fieldbackground=[("readonly", "#0D1114")], foreground=[("readonly", COLORS["text"])])
        style.configure("Dark.Treeview", rowheight=34, font=("Segoe UI", 9), background="#111619", fieldbackground="#111619", foreground=COLORS["text"], borderwidth=0)
        style.configure("Dark.Treeview.Heading", font=("Segoe UI Semibold", 9), background="#20272B", foreground="#D9DEDE", relief="flat", padding=(8, 8))
        style.map("Dark.Treeview", background=[("selected", "#655315")], foreground=[("selected", "#FFFFFF")])
        style.configure("Dark.Vertical.TScrollbar", background="#252D31", troughcolor="#111619", bordercolor="#111619", arrowcolor=COLORS["yellow"])
        style.configure("TLabelframe", background=COLORS["panel"], foreground=COLORS["text"], bordercolor=COLORS["line"])
        style.configure("TLabelframe.Label", background=COLORS["panel"], foreground=COLORS["yellow"], font=("Segoe UI Semibold", 9))

    def _build_shell(self) -> None:
        shell = tk.Frame(self.root, bg=COLORS["bg"])
        shell.pack(fill="both", expand=True)
        shell.grid_rowconfigure(0, weight=1)
        shell.grid_columnconfigure(1, weight=1)

        self.sidebar = tk.Frame(shell, bg=COLORS["sidebar"], width=224, highlightthickness=1, highlightbackground="#20272B")
        self.sidebar.grid(row=0, column=0, sticky="nsw")
        self.sidebar.grid_propagate(False)

        brand = tk.Frame(self.sidebar, bg=COLORS["sidebar"], padx=18, pady=20)
        brand.pack(fill="x")
        logo_row = tk.Frame(brand, bg=COLORS["sidebar"])
        logo_row.pack(anchor="w")
        logo = tk.Canvas(logo_row, width=34, height=34, bg=COLORS["yellow"], highlightthickness=0)
        logo.pack(side="left")
        logo.create_text(17, 17, text="P", fill="#111416", font=("Segoe UI Black", 22, "bold"))
        tk.Label(logo_row, text="ParkControl", bg=COLORS["sidebar"], fg=COLORS["text"], font=("Segoe UI Semibold", 17)).pack(side="left", padx=(10, 0))
        tk.Label(brand, text="GESTÃO DE ESTACIONAMENTO", bg=COLORS["sidebar"], fg="#A9B1B3", font=("Consolas", 8, "bold")).pack(anchor="w", pady=(7, 0))
        tk.Frame(self.sidebar, bg="#252C30", height=1).pack(fill="x", padx=16, pady=(2, 14))

        nav = [
            ("dashboard", "Dashboard", "table-cells-large"),
            ("vehicles", "Veículos", "car-side"),
            ("entry", "Entrada", "right-to-bracket"),
            ("exit", "Saída", "right-from-bracket"),
            ("reports", "Relatórios", "chart-column"),
            ("settings", "Configurações", "gear"),
        ]
        for key, label, icon_name in nav:
            row = tk.Frame(self.sidebar, bg=COLORS["sidebar"], height=45)
            row.pack(fill="x", padx=10, pady=3)
            row.pack_propagate(False)
            icon = tk.Canvas(row, width=28, height=25, bg=COLORS["sidebar"], highlightthickness=0)
            icon.pack(side="left", padx=(11, 8))
            self._draw_nav_icon(icon, icon_name, "#AAB2B5")
            btn = tk.Button(
                row,
                text=label,
                anchor="w",
                bg=COLORS["sidebar"],
                fg="#C8CFD0",
                activebackground="#252C30",
                activeforeground=COLORS["yellow"],
                relief="flat",
                bd=0,
                borderwidth=0,
                highlightthickness=0,
                overrelief="flat",
                cursor="hand2",
                font=("Segoe UI Semibold", 10),
                padx=2,
                pady=10,
                command=lambda page=key: self.show_page_key(page),
            )
            btn.pack(side="left", fill="both", expand=True)
            row.bind("<Button-1>", lambda _event, page=key: self.show_page_key(page))
            icon.bind("<Button-1>", lambda _event, page=key: self.show_page_key(page))
            self.nav_buttons[key] = (row, btn, icon, icon_name)

        spacer = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        spacer.pack(fill="both", expand=True)

        status = tk.Frame(self.sidebar, bg="#11171A", padx=13, pady=12, highlightthickness=1, highlightbackground="#273136")
        status.pack(fill="x", padx=14, pady=(8, 10))
        line = tk.Frame(status, bg="#11171A")
        line.pack(anchor="w")
        tk.Canvas(line, width=12, height=12, bg="#11171A", highlightthickness=0).pack(side="left")
        dot = line.winfo_children()[0]
        dot.create_oval(2, 2, 10, 10, fill=COLORS["green"], outline="")
        tk.Label(line, text="Sistema local", bg="#11171A", fg="#7ED79B", font=("Segoe UI Semibold", 9)).pack(side="left", padx=(6, 0))
        tk.Label(status, text="Dados conectados ao banco\nde estacionamento.", bg="#11171A", fg="#9AA4A8", font=("Segoe UI", 8), justify="left").pack(anchor="w", pady=(5, 0))

        tagline = tk.Frame(self.sidebar, bg=COLORS["sidebar"], padx=18, pady=7)
        tagline.pack(fill="x")
        tk.Label(tagline, text="Estacionamento organizado,\ncom mais controle.", bg=COLORS["sidebar"], fg="#C6C6C0", font=("Segoe Script", 11, "italic"), justify="left").pack(anchor="w")
        stripe = tk.Canvas(self.sidebar, height=24, bg=COLORS["sidebar"], highlightthickness=0)
        stripe.pack(fill="x", side="bottom")
        self._draw_hazard_stripe(stripe)

        self.main_area = tk.Frame(shell, bg=COLORS["bg"])
        self.main_area.grid(row=0, column=1, sticky="nsew")
        self.main_area.grid_rowconfigure(0, weight=1)
        self.main_area.grid_columnconfigure(0, weight=1)
        self.page_host = tk.Frame(self.main_area, bg=COLORS["bg"])
        self.page_host.grid(row=0, column=0, sticky="nsew")

    def _icon_photo(self, name: str, color: str, size: tuple[int, int]) -> Any:
        """Carrega um ícone Font Awesome local e aplica a cor da interface."""
        from PIL import Image, ImageTk

        width, height = max(1, int(size[0])), max(1, int(size[1]))
        normalized_color = color.upper()
        cache_key = (name, normalized_color, width, height)
        cached = self._icon_photo_cache.get(cache_key)
        if cached is not None:
            return cached

        source = self._icon_source_cache.get(name)
        if source is None:
            icon_path = BASE_DIR / "assets" / "icons" / "png" / f"{name}.png"
            if not icon_path.is_file():
                raise FileNotFoundError(f"Ícone não encontrado: {icon_path}")
            with Image.open(icon_path) as opened:
                source = opened.convert("RGBA")
            self._icon_source_cache[name] = source

        resampling = getattr(Image, "Resampling", Image)
        rgb = tuple(int(normalized_color[index:index + 2], 16) for index in (1, 3, 5))
        if name == "car-top-view":
            # Colore somente a carroceria, preservando vidro, pneus e detalhes.
            tinted = render_vehicle_art(source, normalized_color, (width, height))
        else:
            alpha = source.getchannel("A").resize((width, height), resampling.LANCZOS)
            tinted = Image.new("RGBA", (width, height), rgb + (0,))
            tinted.putalpha(alpha)
        photo = ImageTk.PhotoImage(tinted, master=self.root)
        self._icon_photo_cache[cache_key] = photo
        return photo

    def _draw_canvas_icon(
        self,
        canvas: tk.Canvas,
        name: str,
        color: str,
        x: float,
        y: float,
        size: tuple[int, int],
        *,
        tags: tuple[str, ...] = (),
    ) -> int:
        photo = self._icon_photo(name, color, size)
        return canvas.create_image(x, y, image=photo, anchor="center", tags=tags)

    def _draw_nav_icon(self, canvas: tk.Canvas, name: str, color: str) -> None:
        canvas.delete("all")
        self._draw_canvas_icon(canvas, name, color, 13.5, 12, (19, 19))

    @staticmethod
    def _draw_hazard_stripe(canvas: tk.Canvas) -> None:
        canvas.delete("all")
        width = max(canvas.winfo_width(), 224)
        canvas.create_rectangle(0, 0, width, 24, fill="#171C1F", outline="")
        for x in range(-20, width + 25, 42):
            canvas.create_polygon(x, 24, x + 16, 24, x + 34, 0, x + 18, 0, fill=COLORS["yellow"], outline="")

    def _register_page(self, key: str, frame: tk.Frame) -> None:
        self.pages[key] = frame
        frame.place(relx=0, rely=0, relwidth=1, relheight=1)

    def show_page(self, page: tk.Widget) -> None:
        page.tkraise()
        for key, frame in self.pages.items():
            if frame is page:
                self.current_page_key = key
                break
        self._update_nav_state()
        if self.current_page_key == "dashboard":
            self.refresh_dashboard()

    def show_page_key(self, key: str) -> None:
        page = self.pages.get(key)
        if page is not None:
            self.show_page(page)

    def _update_nav_state(self) -> None:
        for key, widgets in self.nav_buttons.items():
            row, button, icon, icon_name = widgets
            active = key == self.current_page_key
            background = COLORS["yellow"] if active else COLORS["sidebar"]
            foreground = "#111416" if active else "#C8CFD0"
            row.configure(bg=background)
            button.configure(
                bg=background,
                fg=foreground,
                activebackground=COLORS["yellow2"] if active else "#252C30",
                activeforeground="#111416" if active else COLORS["yellow"],
            )
            icon.configure(bg=background)
            self._draw_nav_icon(icon, icon_name, "#111416" if active else "#AAB2B5")

    @staticmethod
    def _nav_icon_name(key: str) -> str:
        return {
            "dashboard": "table-cells-large",
            "vehicles": "car-side",
            "entry": "right-to-bracket",
            "exit": "right-from-bracket",
            "reports": "chart-column",
            "settings": "gear",
        }.get(key, "table-cells-large")

    @staticmethod
    def _page_frame(master: tk.Widget) -> tk.Frame:
        return tk.Frame(master, bg=COLORS["bg"], padx=18, pady=16)

    def _tab(self, _router: PageRouter, title: str, key: str) -> tk.Frame:
        frame = self._page_frame(self.page_host)
        self._register_page(key, frame)
        return frame

    # ------------------------------------------------------------------
    # Dashboard
    # ------------------------------------------------------------------
    def _build_patio_tab(self) -> None:
        self.patio_tab = self._page_frame(self.page_host)
        self._register_page("dashboard", self.patio_tab)
        self.patio_tab.grid_columnconfigure(0, weight=1)

        self.hero_canvas = tk.Canvas(self.patio_tab, height=158, bg="#171C20", highlightthickness=0)
        self.hero_canvas.grid(row=0, column=0, sticky="ew", pady=(0, 11))
        self.hero_canvas.bind("<Configure>", self._on_hero_resize)
        self._load_hero_asset()

        self.stats_row = tk.Frame(self.patio_tab, bg=COLORS["bg"])
        self.stats_row.grid(row=1, column=0, sticky="ew", pady=(0, 11))
        for col in range(4):
            self.stats_row.grid_columnconfigure(col, weight=1, uniform="metrics")
        self.metric_refs: dict[str, tuple[tk.Canvas, int]] = {}
        self.metric_values: dict[str, str] = {"vehicles": "0", "entries": "0", "exits": "0", "revenue": "R$ 0,00"}
        self._metric_card(self.stats_row, 0, "NO PÁTIO", "0", COLORS["yellow"], "car-side", "vehicles")
        self._metric_card(self.stats_row, 1, "ENTRADAS HOJE", "0", COLORS["green"], "right-to-bracket", "entries")
        self._metric_card(self.stats_row, 2, "SAÍDAS HOJE", "0", COLORS["orange"], "right-from-bracket", "exits")
        self._metric_card(self.stats_row, 3, "ARRECADAÇÃO HOJE", "R$ 0,00", "#9270D4", "coins", "revenue")

        center = tk.Frame(self.patio_tab, bg=COLORS["bg"])
        center.grid(row=2, column=0, sticky="nsew", pady=(0, 11))
        center.grid_columnconfigure(0, weight=6, uniform="center")
        center.grid_columnconfigure(1, weight=4, uniform="center")
        center.grid_rowconfigure(0, weight=1)
        self.patio_tab.grid_rowconfigure(2, weight=1)

        self.map_panel = tk.Frame(center, bg=COLORS["panel"], highlightthickness=1, highlightbackground=COLORS["line"])
        self.map_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 9))
        self._build_map_panel()

        self.recent_panel = tk.Frame(center, bg=COLORS["panel"], highlightthickness=1, highlightbackground=COLORS["line"])
        self.recent_panel.grid(row=0, column=1, sticky="nsew", padx=(9, 0))
        self._build_recent_panel()

        self.quick_actions = tk.Frame(self.patio_tab, bg=COLORS["bg"])
        self.quick_actions.grid(row=3, column=0, sticky="ew")
        for col in range(3):
            self.quick_actions.grid_columnconfigure(col, weight=1, uniform="quick")
        self._quick_action(self.quick_actions, 0, "NOVA ENTRADA", "Registrar veículo no pátio", "road-barrier", lambda: self.show_page(self.entry_tab))
        self._quick_action(self.quick_actions, 1, "REGISTRAR SAÍDA", "Finalizar permanência", "car-side", lambda: self.show_page(self.exit_tab))
        self._quick_action(self.quick_actions, 2, "RELATÓRIOS", "Visualizar e exportar", "file-pdf", lambda: self.show_page(self.reports_tab))

    def _load_hero_asset(self) -> None:
        path = BASE_DIR / "assets" / "garage_header.png"
        try:
            from PIL import Image, ImageTk
            self._hero_source = Image.open(path).convert("RGB")
            self._hero_image_module = (Image, ImageTk)
        except Exception:
            self._hero_source = None
            self._hero_image_module = None

    def _on_hero_resize(self, event: tk.Event) -> None:
        canvas = self.hero_canvas
        width = max(int(event.width), 1)
        height = max(int(event.height), 1)
        canvas.delete("all")
        if self._hero_source is not None and self._hero_image_module is not None:
            Image, ImageTk = self._hero_image_module
            resampling = getattr(Image, "Resampling", Image)
            resized = self._hero_source.resize((width, height), resampling.LANCZOS)
            self._hero_photo = ImageTk.PhotoImage(resized)
            canvas.create_image(0, 0, image=self._hero_photo, anchor="nw")
        else:
            canvas.create_rectangle(0, 0, width, height, fill="#151B1E", outline="")
            for x in range(0, width, 95):
                canvas.create_line(x, 0, x + 70, height, fill="#242C30", width=2)
        canvas.create_rectangle(0, 0, width, height, fill="#050708", stipple="gray50", outline="")
        canvas.create_text(28, 30, text="BEM-VINDO AO", anchor="w", fill="#F2F2EE", font=("Segoe UI Semibold", 17))
        canvas.create_text(26, 81, text="Park", anchor="w", fill="#FFFFFF", font=("Segoe UI", 39, "bold", "italic"))
        canvas.create_text(130, 81, text="Control", anchor="w", fill=COLORS["yellow"], font=("Segoe UI", 39, "bold", "italic"))
        canvas.create_text(30, 120, text="Controle inteligente para o seu estacionamento.", anchor="w", fill="#E1E4E2", font=("Segoe UI", 11))
        canvas.create_rectangle(29, 139, 236, 143, fill=COLORS["yellow"], outline="")

        card_x = width - 220
        canvas.create_rectangle(card_x, 18, width - 18, height - 18, fill="#080B0D", outline="#62696B", width=1)
        self.hero_date_id = canvas.create_text(card_x + 58, 56, text="", anchor="w", fill="#F4F4F0", font=("Segoe UI Semibold", 11))
        self.hero_day_id = canvas.create_text(card_x + 58, 76, text="", anchor="w", fill="#B7C0C2", font=("Segoe UI", 9))
        self.hero_time_id = canvas.create_text(card_x + 58, 113, text="", anchor="w", fill="#F4F4F0", font=("Segoe UI Semibold", 12))
        self._draw_calendar_icon(canvas, card_x + 27, 56, COLORS["yellow"])
        self._draw_clock_icon(canvas, card_x + 27, 113, COLORS["yellow"])
        self._update_clock_labels()

    def _draw_calendar_icon(self, canvas: tk.Canvas, x: int, y: int, color: str) -> None:
        self._draw_canvas_icon(canvas, "calendar-days", color, x, y, (21, 21))

    def _draw_clock_icon(self, canvas: tk.Canvas, x: int, y: int, color: str) -> None:
        self._draw_canvas_icon(canvas, "clock", color, x, y, (21, 21))

    def _update_clock_labels(self) -> None:
        if not hasattr(self, "hero_canvas"):
            return
        now = datetime.now()
        days = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
        month_date = now.strftime("%d/%m/%Y")
        try:
            self.hero_canvas.itemconfigure(self.hero_date_id, text=month_date)
            self.hero_canvas.itemconfigure(self.hero_day_id, text=days[now.weekday()])
            self.hero_canvas.itemconfigure(self.hero_time_id, text=now.strftime("%H:%M"))
        except (AttributeError, tk.TclError):
            pass

    def _update_clock(self) -> None:
        self._update_clock_labels()
        self._clock_job = self.root.after(1000, self._update_clock)

    def _metric_card(self, parent: tk.Widget, column: int, title: str, value: str, accent: str, icon: str, key: str) -> None:
        card = tk.Canvas(parent, height=86, bg=COLORS["bg"], highlightthickness=0, bd=0)
        card.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 5, 5 if column < 3 else 0))
        card.bind("<Configure>", lambda event, c=card, t=title, a=accent, i=icon, k=key: self._draw_metric_card(c, t, a, i, k, event.width, event.height))
        self.metric_refs[key] = (card, 0)
        # Desenha já na criação para que os dados reais do banco possam atualizar os valores
        # antes mesmo de o primeiro evento Configure ser disparado.
        self._draw_metric_card(card, title, accent, icon, key, 260, 86)

    def _draw_metric_card(self, canvas: tk.Canvas, title: str, accent: str, icon: str, key: str, width: int, height: int) -> None:
        canvas.delete("all")
        w, h = max(width, 180), max(height, 70)
        canvas.create_polygon(0, 8, 13, 0, w - 18, 0, w, 12, w - 10, h, 0, h, fill="#151B1E", outline="#343C40", width=1)
        canvas.create_polygon(0, 8, 12, 0, 18, 0, 8, h, 0, h, fill=accent, outline="")
        canvas.create_line(18, h - 2, w - 24, h - 2, fill=accent, width=2)
        self._draw_metric_icon(canvas, icon, w - 44, h / 2, accent)
        canvas.create_text(25, 23, text=title, anchor="w", fill="#AAB3B5", font=("Consolas", 8, "bold"))
        initial = self.metric_values.get(key, "R$ 0,00" if key == "revenue" else "0")
        item_id = canvas.create_text(25, 53, text=initial, anchor="w", fill="#FFFFFF", font=("Segoe UI Semibold", 22 if key != "revenue" else 19))
        self.metric_refs[key] = (canvas, item_id)

    def _draw_metric_icon(self, canvas: tk.Canvas, icon: str, x: float, y: float, color: str) -> None:
        # Indicadores superiores usam SVGs originais rasterizados em alta resolução
        # e exibidos em tamanho maior para reduzir serrilhado em telas Windows HiDPI.
        self._draw_canvas_icon(canvas, icon, color, x, y, (44, 44))

    def _set_metric(self, key: str, value: str) -> None:
        self.metric_values[key] = value
        ref = self.metric_refs.get(key)
        if ref:
            canvas, item_id = ref
            try:
                canvas.itemconfigure(item_id, text=value)
            except tk.TclError:
                pass

    def _build_map_panel(self) -> None:
        header = tk.Frame(self.map_panel, bg=COLORS["panel"], padx=14, pady=11)
        header.pack(fill="x")
        title = tk.Frame(header, bg=COLORS["panel"])
        title.pack(side="left")
        mark = tk.Canvas(title, width=27, height=27, bg=COLORS["panel"], highlightthickness=0)
        mark.pack(side="left")
        self._draw_canvas_icon(mark, "square-parking", COLORS["yellow"], 13.5, 13.5, (22, 22))
        tk.Label(title, text="Mapa do Estacionamento", bg=COLORS["panel"], fg=COLORS["text"], font=("Segoe UI Semibold", 12)).pack(side="left", padx=(9, 0))
        legend = tk.Frame(header, bg=COLORS["panel"])
        legend.pack(side="right")
        self._legend_item(legend, COLORS["green"], "Livre")
        self._legend_item(legend, COLORS["red"], "Ocupada")
        self._legend_item(legend, COLORS["yellow"], "Selecionada")

        canvas_holder = tk.Frame(self.map_panel, bg="#12181B")
        canvas_holder.pack(fill="both", expand=True, padx=10, pady=(0, 5))
        self.patio_canvas = tk.Canvas(canvas_holder, bg="#12181B", highlightthickness=0, borderwidth=0, width=730, height=290, yscrollincrement=22)
        self.patio_canvas.pack(side="left", fill="both", expand=True)
        self.map_scrollbar = ttk.Scrollbar(canvas_holder, orient="vertical", command=self.patio_canvas.yview, style="Dark.Vertical.TScrollbar")
        self.map_scrollbar.pack(side="right", fill="y")
        self.patio_canvas.configure(yscrollcommand=self.map_scrollbar.set)
        self.patio_canvas.bind("<Configure>", self._on_map_resize)
        self.patio_canvas.bind_all("<MouseWheel>", self._on_mousewheel, add="+")
        self._build_detail_panel()

    @staticmethod
    def _legend_item(parent: tk.Widget, color: str, text: str) -> None:
        item = tk.Frame(parent, bg=COLORS["panel"])
        item.pack(side="left", padx=(0, 9))
        tk.Canvas(item, width=10, height=10, bg=COLORS["panel"], highlightthickness=0).pack(side="left")
        dot = item.winfo_children()[0]
        dot.create_oval(1, 1, 9, 9, fill=color, outline="")
        tk.Label(item, text=text, bg=COLORS["panel"], fg="#C7CDCE", font=("Segoe UI", 8)).pack(side="left", padx=(4, 0))

    def _build_detail_panel(self) -> None:
        self.detail_panel = tk.Frame(self.map_panel, bg="#1A2023", padx=12, pady=8, highlightthickness=1, highlightbackground="#30393E")
        self.detail_panel.pack(fill="x", padx=10, pady=(0, 7))

        top_row = tk.Frame(self.detail_panel, bg="#1A2023")
        top_row.pack(fill="x")
        self.detail_status = tk.Label(top_row, text="SEM SELEÇÃO", bg="#353D41", fg="#D9DEDF", font=("Consolas", 8, "bold"), padx=8, pady=5)
        self.detail_status.pack(side="left", padx=(0, 12))
        self.detail_code = tk.Label(top_row, text="—", bg="#1A2023", fg=COLORS["yellow"], font=("Consolas", 17, "bold"))
        self.detail_code.pack(side="left", padx=(0, 14))
        self.detail_plate = tk.Label(top_row, text="Selecione uma vaga", bg="#1A2023", fg=COLORS["text"], font=("Segoe UI Semibold", 10), anchor="w")
        self.detail_plate.pack(side="left", fill="x", expand=True)
        self.detail_action = tk.Button(top_row, text="SELECIONE UMA VAGA", command=lambda: None, state="disabled", bg="#333B3F", fg="#899397", disabledforeground="#899397", relief="flat", cursor="arrow", font=("Consolas", 8, "bold"), padx=11, pady=8)
        self.detail_action.pack(side="right", padx=(8, 0))

        bottom_row = tk.Frame(self.detail_panel, bg="#1A2023")
        bottom_row.pack(fill="x", pady=(7, 0))
        self.detail_location = self._detail_field(bottom_row, "LOCALIZAÇÃO", "—", width=25)
        self.detail_entry = self._detail_field(bottom_row, "ENTRADA", "—", width=22)
        self.detail_record = self._detail_field(bottom_row, "REGISTRO", "—", width=12)
        self.detail_hint = tk.Label(self.map_panel, text="Selecione uma vaga numerada para consultar o veículo ou iniciar uma operação.", bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 8), anchor="w")
        self.detail_hint.pack(fill="x", padx=13, pady=(0, 7))

    def _detail_field(self, parent: tk.Widget, label: str, value: str, *, width: int = 18) -> tk.Label:
        block = tk.Frame(parent, bg="#1A2023")
        block.pack(side="left", padx=(0, 10))
        tk.Label(block, text=label, bg="#1A2023", fg="#849094", font=("Consolas", 7, "bold")).pack(anchor="w")
        result = tk.Label(block, text=value, bg="#1A2023", fg="#E6E9E7", font=("Segoe UI Semibold", 8), width=width, anchor="w")
        result.pack(anchor="w", pady=(2, 0))
        return result

    def _build_recent_panel(self) -> None:
        header = tk.Frame(self.recent_panel, bg=COLORS["panel"], padx=14, pady=12)
        header.pack(fill="x")
        clock_icon = tk.Canvas(header, width=27, height=27, bg=COLORS["panel"], highlightthickness=0)
        clock_icon.pack(side="left")
        self._draw_canvas_icon(clock_icon, "clock-rotate-left", COLORS["yellow"], 13.5, 13.5, (22, 22))
        tk.Label(header, text="Movimentação Recente", bg=COLORS["panel"], fg=COLORS["text"], font=("Segoe UI Semibold", 12)).pack(side="left", padx=(8, 0))
        tk.Button(header, text="Ver todos  →", command=lambda: self.show_page(self.movements_tab), bg=COLORS["panel"], fg=COLORS["yellow"], activebackground=COLORS["panel"], activeforeground="#FFE17A", relief="flat", cursor="hand2", font=("Segoe UI Semibold", 8)).pack(side="right")

        table_wrap = tk.Frame(self.recent_panel, bg=COLORS["panel"])
        table_wrap.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        columns = ("placa", "tipo", "horario", "status")
        self.recent_tree = ttk.Treeview(table_wrap, columns=columns, show="headings", height=7, style="Dark.Treeview")
        labels = {"placa": "Placa", "tipo": "Tipo", "horario": "Horário", "status": "Status"}
        widths = {"placa": 105, "tipo": 82, "horario": 72, "status": 90}
        for col in columns:
            self.recent_tree.heading(col, text=labels[col])
            self.recent_tree.column(col, width=widths[col], anchor="center", stretch=True)
        self.recent_tree.tag_configure("entrada", foreground="#8BE0A7")
        self.recent_tree.tag_configure("saida", foreground="#F7B66D")
        self.recent_tree.pack(fill="both", expand=True)
        self.recent_tree.bind("<Double-1>", self._open_recent_event)

        self.recent_empty = tk.Label(table_wrap, text="Nenhuma movimentação registrada ainda.", bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 9))
        self.recent_empty.place(relx=0.5, rely=0.53, anchor="center")

    def _quick_action(self, parent: tk.Widget, column: int, title: str, subtitle: str, icon: str, command: Any) -> None:
        frame = tk.Frame(parent, bg="#151B1E", height=73, highlightthickness=1, highlightbackground="#343D41", cursor="hand2")
        frame.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 5, 5 if column < 2 else 0))
        frame.grid_propagate(False)
        art = tk.Canvas(frame, width=94, height=73, bg="#20272B", highlightthickness=0)
        art.pack(side="left", fill="y")
        self._draw_action_icon(art, icon)
        labels = tk.Frame(frame, bg="#151B1E")
        labels.pack(side="left", fill="both", expand=True, padx=10, pady=12)
        tk.Label(labels, text=title, bg="#151B1E", fg=COLORS["text"], font=("Segoe UI Semibold", 10)).pack(anchor="w")
        tk.Label(labels, text=subtitle, bg="#151B1E", fg="#9BA5A8", font=("Segoe UI", 8)).pack(anchor="w", pady=(3, 0))
        arrow = tk.Canvas(frame, width=42, height=73, bg="#151B1E", highlightthickness=0)
        arrow.pack(side="right")
        self._draw_canvas_icon(arrow, "circle-arrow-right", COLORS["yellow"], 21, 36.5, (27, 27))
        for widget in (frame, art, labels, arrow, *labels.winfo_children()):
            widget.bind("<Button-1>", lambda _event, action=command: action())

    def _draw_action_icon(self, canvas: tk.Canvas, name: str) -> None:
        canvas.delete("all")
        self._draw_canvas_icon(canvas, name, "#E6E9E7", 47, 36.5, (49, 49))

    # ------------------------------------------------------------------
    # Mapa operacional
    # ------------------------------------------------------------------
    def _on_mousewheel(self, event: tk.Event) -> None:
        if self.current_page_key == "dashboard" and hasattr(self, "patio_canvas"):
            try:
                self.patio_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
            except tk.TclError:
                pass

    def _on_map_resize(self, event: tk.Event) -> None:
        size = (int(event.width), int(event.height))
        if size != self._map_size:
            self._map_size = size
            self._draw_patio_map()

    def _draw_patio_map(self) -> None:
        if not hasattr(self, "patio_canvas"):
            return
        canvas = self.patio_canvas
        canvas.delete("all")
        width = max(canvas.winfo_width(), 620)
        viewport_height = max(canvas.winfo_height(), 250)
        canvas.create_text(18, 14, text="PLANTA OPERACIONAL  /  SETORES E POSIÇÕES", anchor="w", fill="#BFC8C8", font=("Consolas", 8, "bold"))
        canvas.create_line(18, 29, width - 18, 29, fill="#303B40", width=1)

        if not self.vacancies_cache:
            canvas.create_text(width / 2, viewport_height / 2, text="NENHUMA VAGA ATIVA CADASTRADA", fill="#D4D8D5", font=("Consolas", 10, "bold"))
            canvas.configure(scrollregion=(0, 0, width, viewport_height))
            return

        sectors: dict[str, list[dict[str, Any]]] = {}
        for vacancy in self.vacancies_cache:
            sectors.setdefault(str(vacancy["setor"]), []).append(vacancy)
        sector_names = sorted(sectors, key=str.casefold)
        margin_x, gap_x = 18, 14
        sector_width = max(235, (width - 2 * margin_x - gap_x) / 2)
        bay_height, road_gap, header_height = 92, 24, 42
        max_rows = max(max(int(item["linha"]) for item in sectors[name]) for name in sector_names)
        sector_height = header_height + max_rows * bay_height + max(0, max_rows - 1) * road_gap + 8
        sector_rows = (len(sector_names) + 1) // 2
        content_height = 40 + sector_rows * (sector_height + 12)

        for idx, sector_name in enumerate(sector_names):
            rows = sectors[sector_name]
            col_idx, row_idx = idx % 2, idx // 2
            x = margin_x + col_idx * (sector_width + gap_x)
            y = 42 + row_idx * (sector_height + 12)
            max_columns = max(int(item["coluna"]) for item in rows)
            slot_width = (sector_width - 22) / max_columns

            canvas.create_rectangle(x, y, x + sector_width, y + sector_height, fill="#20282C", outline="#465258", width=1)
            canvas.create_rectangle(x, y, x + 4, y + sector_height, fill=COLORS["yellow"], outline="")
            canvas.create_text(x + 14, y + 17, text=f"SETOR {sector_name.upper()}", anchor="w", fill=COLORS["text"], font=("Consolas", 9, "bold"))
            canvas.create_text(x + sector_width - 10, y + 17, text=f"{len(rows):02d} VAGAS", anchor="e", fill="#AAB4B6", font=("Consolas", 7, "bold"))
            canvas.create_line(x + 12, y + 29, x + sector_width - 10, y + 29, fill="#465258")
            by_pos = {(int(v["linha"]), int(v["coluna"])): v for v in rows}

            for row_no in range(1, max_rows + 1):
                row_y = y + header_height + (row_no - 1) * (bay_height + road_gap)
                if row_no > 1:
                    road_top, road_bottom = row_y - road_gap + 3, row_y - 3
                    canvas.create_rectangle(x + 10, road_top, x + sector_width - 10, road_bottom, fill="#151B1E", outline="#3B454A")
                    cy = (road_top + road_bottom) / 2
                    canvas.create_line(x + 20, cy, x + sector_width - 20, cy, fill="#7B6A35", dash=(8, 7))
                    canvas.create_text(x + sector_width / 2, cy - 1, text="CIRCULAÇÃO", fill="#758084", font=("Consolas", 6, "bold"))

                for col_no in range(1, max_columns + 1):
                    vacancy = by_pos.get((row_no, col_no))
                    if vacancy is None:
                        continue
                    vacancy_id = int(vacancy["id"])
                    occupied = vacancy["situacao"] == "Ocupada"
                    selected = vacancy_id == self.selected_vacancy_id
                    sx1 = x + 10 + (col_no - 1) * slot_width + 2
                    sx2 = x + 10 + col_no * slot_width - 3
                    sy1, sy2 = row_y, row_y + bay_height - 4
                    tag = f"spot_{vacancy_id}"
                    border = COLORS["yellow"] if selected else (COLORS["red"] if occupied else COLORS["green"])
                    fill = "#34383A" if occupied else "#263238"
                    canvas.create_rectangle(sx1, sy1, sx2, sy2, fill=fill, outline=border, width=3 if selected else 1, tags=(tag,))
                    canvas.create_text((sx1 + sx2) / 2, sy1 + 10, text=str(vacancy["codigo"]), fill=COLORS["yellow"] if selected else "#E1E4E0", font=("Consolas", 7, "bold"), tags=(tag,))
                    cx = (sx1 + sx2) / 2
                    if occupied:
                        plate = (vacancy.get("placa") or "SEM PLACA").upper()
                        self._draw_vehicle(canvas, cx, sy1 + 45, tag, plate)
                        canvas.create_text(cx, sy2 - 7, text=plate, fill="#F0F0EA", font=("Consolas", 5, "bold"), tags=(tag,))
                    else:
                        canvas.create_line(cx - 7, sy1 + 47, cx + 7, sy1 + 47, fill="#4E8D65", width=2, tags=(tag,))
                        canvas.create_line(cx, sy1 + 40, cx, sy1 + 54, fill="#4E8D65", width=2, tags=(tag,))
                        canvas.create_text(cx, sy2 - 9, text="LIVRE", fill="#79C48D", font=("Consolas", 6, "bold"), tags=(tag,))
                    canvas.tag_bind(tag, "<Button-1>", lambda _event, selected_id=vacancy_id: self.select_vacancy(selected_id))
                    canvas.tag_bind(tag, "<Enter>", lambda _event: canvas.configure(cursor="hand2"))
                    canvas.tag_bind(tag, "<Leave>", lambda _event: canvas.configure(cursor=""))

        canvas.configure(scrollregion=(0, 0, width, max(viewport_height, content_height)))
        if content_height > viewport_height + 2:
            if not self.map_scrollbar.winfo_manager():
                self.map_scrollbar.pack(side="right", fill="y")
        elif self.map_scrollbar.winfo_manager():
            self.map_scrollbar.pack_forget()

    @staticmethod
    def _vehicle_color_for(plate: str) -> str:
        """Escolhe uma cor pseudoaleatória, porém estável, para cada placa."""
        normalized = "".join(character for character in str(plate).upper() if character.isalnum())
        if not normalized:
            return "#87949A"
        digest = hashlib.sha256(normalized.encode("utf-8")).digest()
        hue = int.from_bytes(digest[:2], "big") / 65535
        saturation = 0.38 + (digest[2] / 255) * 0.18
        lightness = 0.55 + (digest[3] / 255) * 0.10
        red, green, blue = colorsys.hls_to_rgb(hue, lightness, saturation)
        return "#{:02X}{:02X}{:02X}".format(
            round(red * 255), round(green * 255), round(blue * 255)
        )

    def _draw_vehicle(
        self, canvas: tk.Canvas, center_x: float, center_y: float, tag: str, plate: str
    ) -> None:
        # Ícone externo em vista superior, maior e com pintura individual por placa.
        # O tamanho maior usa melhor a vaga sem invadir a placa exibida abaixo.
        color = self._vehicle_color_for(plate)
        self._draw_canvas_icon(canvas, "car-top-view", color, center_x, center_y, (34, 68), tags=(tag,))

    def select_vacancy(self, vacancy_id: int) -> None:
        self.selected_vacancy_id = int(vacancy_id)
        self._draw_selected_details()
        self._draw_patio_map()

    def _draw_selected_details(self) -> None:
        if not hasattr(self, "detail_status"):
            return
        selected = next((item for item in self.vacancies_cache if int(item["id"]) == self.selected_vacancy_id), None)
        if selected is None:
            self.detail_status.config(text="SEM SELEÇÃO", bg="#353D41", fg="#D9DEDF")
            self.detail_code.config(text="—")
            self.detail_plate.config(text="Selecione uma vaga")
            self.detail_location.config(text="—")
            self.detail_entry.config(text="—")
            self.detail_record.config(text="—")
            self.detail_hint.config(text="Selecione uma vaga numerada para consultar o veículo ou iniciar uma operação.")
            self.detail_action.config(text="SELECIONE UMA VAGA", command=lambda: None, state="disabled", bg="#333B3F", fg="#899397", cursor="arrow")
            return

        self.detail_code.config(text=str(selected["codigo"]))
        self.detail_location.config(text=f"Setor {selected['setor']} · L{selected['linha']} · C{selected['coluna']}")
        record_id = selected.get("registro_id")
        record = self.records_by_id.get(int(record_id)) if record_id is not None else None
        if selected["situacao"] == "Ocupada":
            self.detail_status.config(text="OCUPADA", bg="#5A2528", fg="#FF9A9A")
            self.detail_plate.config(text=selected.get("placa") or "PLACA NÃO INFORMADA")
            if record:
                self.detail_entry.config(text=f"{record.get('data') or '—'} {record.get('entrada') or '—'}")
                self.detail_record.config(text=f"#{record['id']}")
            else:
                self.detail_entry.config(text="Horário indisponível")
                self.detail_record.config(text=f"#{record_id or '—'}")
            self.detail_hint.config(text="Veículo nesta posição. A ação prepara a saída, sem concluir a operação automaticamente.")
            self.detail_action.config(text="PREPARAR SAÍDA", command=self._prepare_exit_from_map, state="normal", bg=COLORS["yellow"], fg="#111416", cursor="hand2")
        else:
            self.detail_status.config(text="LIVRE", bg="#164E33", fg="#8DE7AC")
            self.detail_plate.config(text="Nenhum veículo associado")
            self.detail_entry.config(text="—")
            self.detail_record.config(text="Aguardando entrada")
            self.detail_hint.config(text="Posição disponível. Selecione a ação para iniciar uma entrada nesta vaga.")
            self.detail_action.config(text="USAR NA ENTRADA", command=self._prepare_entry_from_map, state="normal", bg=COLORS["yellow"], fg="#111416", cursor="hand2")

    def _prepare_entry_from_map(self) -> None:
        selected = next((item for item in self.vacancies_cache if int(item["id"]) == self.selected_vacancy_id), None)
        if selected is None or selected["situacao"] != "Livre":
            messagebox.showwarning("Vaga indisponível", "Selecione uma vaga livre.", parent=self.root)
            return
        self.entry_vacancy.set(str(selected["codigo"]))
        self.show_page(self.entry_tab)
        self.entry_plate.focus_set()

    def _prepare_exit_from_map(self) -> None:
        selected = next((item for item in self.vacancies_cache if int(item["id"]) == self.selected_vacancy_id), None)
        if selected is None or selected["situacao"] != "Ocupada":
            messagebox.showwarning("Veículo não localizado", "A posição já não está ocupada.", parent=self.root)
            return
        plate = (selected.get("placa") or "").strip()
        if not plate:
            messagebox.showwarning("Placa não informada", "O registro não possui uma placa válida.", parent=self.root)
            return
        self.exit_plate.delete(0, tk.END)
        self.exit_plate.insert(0, plate)
        self.show_page(self.exit_tab)
        self.exit_plate.focus_set()

    def show_selected_record_on_map(self) -> None:
        selected = self.records_tree.selection() if hasattr(self, "records_tree") else ()
        if not selected:
            messagebox.showinfo("Localizar no pátio", "Selecione um registro na tabela primeiro.", parent=self.root)
            return
        record = self.records_by_id.get(int(selected[0]))
        if not record:
            messagebox.showwarning("Registro não encontrado", "Atualize a lista e tente novamente.", parent=self.root)
            return
        if record.get("status") != "Dentro":
            messagebox.showinfo("Registro encerrado", "Este veículo já saiu. O mapa mostra somente a ocupação atual.", parent=self.root)
            return
        if record.get("vaga_id") is None:
            messagebox.showinfo("Sem vaga vinculada", "Este registro ativo ainda não possui uma vaga associada. Use Configurações para vinculá-lo.", parent=self.root)
            return
        self.selected_vacancy_id = int(record["vaga_id"])
        self._draw_selected_details()
        self._draw_patio_map()
        self.show_page(self.patio_tab)

    def _open_recent_event(self, _event: object = None) -> None:
        selected = self.recent_tree.selection()
        if not selected:
            return
        event_data = next((item for item in self.recent_events_cache if item["iid"] == selected[0]), None)
        if not event_data:
            return
        record = self.records_by_id.get(int(event_data["record_id"]))
        if record and record.get("status") == "Dentro" and record.get("vaga_id") is not None:
            self.selected_vacancy_id = int(record["vaga_id"])
            self.show_page(self.patio_tab)
            self._draw_selected_details()
            self._draw_patio_map()
        else:
            self.show_page(self.movements_tab)
            if self.records_tree.exists(str(event_data["record_id"])):
                self.records_tree.selection_set(str(event_data["record_id"]))
                self.records_tree.see(str(event_data["record_id"]))

    # ------------------------------------------------------------------
    # Páginas de operação
    # ------------------------------------------------------------------
    def _build_entry_tab(self) -> None:
        self.entry_tab = self._tab(self.notebook, "ENTRADA", "entry")
        self._page_heading(self.entry_tab, "Registrar entrada", "Vincule a placa do veículo a uma vaga livre do estacionamento.", "ENTRADA / CHECK-IN")
        card = self._operation_card(self.entry_tab, "NOVA ENTRADA", "A entrada só será confirmada depois da validação da placa e da disponibilidade da vaga.")
        form = tk.Frame(card, bg=COLORS["panel"], padx=20, pady=18)
        form.pack(fill="x")
        tk.Label(form, text="PLACA DO VEÍCULO", bg=COLORS["panel"], fg=COLORS["muted"], font=("Consolas", 8, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 22), pady=(0, 7))
        tk.Label(form, text="VAGA DISPONÍVEL", bg=COLORS["panel"], fg=COLORS["muted"], font=("Consolas", 8, "bold")).grid(row=0, column=1, sticky="w", pady=(0, 7))
        self.entry_plate = ttk.Entry(form, width=26, font=("Consolas", 14), style="Dark.TEntry")
        self.entry_plate.grid(row=1, column=0, sticky="w", padx=(0, 22), pady=(0, 15), ipady=4)
        self.entry_vacancy = ttk.Combobox(form, state="readonly", width=22, style="Dark.TCombobox")
        self.entry_vacancy.grid(row=1, column=1, sticky="w", pady=(0, 15), ipady=4)
        ttk.Button(form, text="Registrar entrada", style="Accent.TButton", command=self.register_entry).grid(row=2, column=0, sticky="w")
        self.entry_availability = tk.Label(card, text="Vagas livres: 0", bg=COLORS["panel"], fg="#91D6A6", font=("Segoe UI Semibold", 9), padx=20, pady=13, anchor="w")
        self.entry_availability.pack(fill="x")

    def _build_exit_tab(self) -> None:
        self.exit_tab = self._tab(self.notebook, "SAÍDA", "exit")
        self._page_heading(self.exit_tab, "Registrar saída", "Finalize a permanência, calcule o valor e libere a vaga automaticamente.", "SAÍDA / CHECK-OUT")
        card = self._operation_card(self.exit_tab, "FINALIZAR PERMANÊNCIA", "Informe a placa do veículo. O sistema localizará a entrada ativa e calculará a cobrança.")
        form = tk.Frame(card, bg=COLORS["panel"], padx=20, pady=18)
        form.pack(fill="x")
        tk.Label(form, text="PLACA DO VEÍCULO", bg=COLORS["panel"], fg=COLORS["muted"], font=("Consolas", 8, "bold")).grid(row=0, column=0, sticky="w", pady=(0, 7))
        self.exit_plate = ttk.Entry(form, width=26, font=("Consolas", 14), style="Dark.TEntry")
        self.exit_plate.grid(row=1, column=0, sticky="w", pady=(0, 15), ipady=4)
        ttk.Button(form, text="Calcular e registrar saída", style="Accent.TButton", command=self.register_exit).grid(row=2, column=0, sticky="w")
        self.exit_result = tk.Label(card, text="", bg=COLORS["panel"], fg=COLORS["text"], font=("Segoe UI Semibold", 11), padx=20, pady=16, justify="left", anchor="w")
        self.exit_result.pack(fill="x")

    def _build_movements_tab(self) -> None:
        self.movements_tab = self._tab(self.notebook, "VEÍCULOS", "vehicles")
        header = tk.Frame(self.movements_tab, bg=COLORS["bg"])
        header.pack(fill="x", pady=(0, 14))
        title_group = tk.Frame(header, bg=COLORS["bg"])
        title_group.pack(side="left")
        tk.Label(title_group, text="Veículos e movimentações", bg=COLORS["bg"], fg=COLORS["text"], font=("Segoe UI Semibold", 22)).pack(anchor="w")
        tk.Label(title_group, text="Histórico completo, localização atual e manutenção de registros.", bg=COLORS["bg"], fg=COLORS["muted"], font=("Segoe UI", 9)).pack(anchor="w", pady=(3, 0))
        actions = tk.Frame(header, bg=COLORS["bg"])
        actions.pack(side="right", anchor="e")
        ttk.Button(actions, text="Localizar no pátio", command=self.show_selected_record_on_map).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Atualizar", command=self.refresh_all).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Gerar PDF", command=self.create_pdf).pack(side="left")

        search_panel = tk.Frame(self.movements_tab, bg=COLORS["panel"], padx=12, pady=10)
        search_panel.pack(fill="x", pady=(0, 10))
        tk.Label(search_panel, text="BUSCAR PLACA OU VAGA", bg=COLORS["panel"], fg=COLORS["muted"], font=("Consolas", 8, "bold")).pack(side="left", padx=(0, 12))
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(search_panel, textvariable=self.search_var, width=30, style="Dark.TEntry")
        self.search_entry.pack(side="left")
        self.search_var.trace_add("write", lambda *_args: self.refresh_records())
        ttk.Button(search_panel, text="Limpar", command=lambda: self.search_var.set("")).pack(side="left", padx=8)

        table_wrap = tk.Frame(self.movements_tab, bg=COLORS["panel"], padx=9, pady=9)
        table_wrap.pack(fill="both", expand=True)
        columns = ("id", "placa", "vaga", "data", "entrada", "saida", "valor", "status")
        self.records_tree = ttk.Treeview(table_wrap, columns=columns, show="headings", height=13, style="Dark.Treeview")
        headings = {"id": "ID", "placa": "Placa", "vaga": "Vaga", "data": "Data entrada", "entrada": "Entrada", "saida": "Saída", "valor": "Valor", "status": "Status"}
        widths = {"id": 56, "placa": 125, "vaga": 90, "data": 130, "entrada": 105, "saida": 105, "valor": 115, "status": 100}
        for column in columns:
            self.records_tree.heading(column, text=headings[column])
            self.records_tree.column(column, width=widths[column], anchor="center")
        self.records_tree.tag_configure("active", foreground="#8DE7AC")
        self.records_tree.tag_configure("closed", foreground="#E4B47A")
        self.records_tree.pack(fill="both", expand=True)
        self.records_tree.bind("<<TreeviewSelect>>", self.on_record_select)

        edit = tk.Frame(self.movements_tab, bg=COLORS["panel"], padx=12, pady=12)
        edit.pack(fill="x", pady=(10, 0))
        tk.Label(edit, text="ID SELECIONADO", bg=COLORS["panel"], fg=COLORS["muted"], font=("Consolas", 8, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 10))
        tk.Label(edit, text="NOVA PLACA", bg=COLORS["panel"], fg=COLORS["muted"], font=("Consolas", 8, "bold")).grid(row=0, column=1, sticky="w", padx=(0, 10))
        self.record_id = ttk.Entry(edit, width=10, state="readonly", style="Dark.TEntry")
        self.record_id.grid(row=1, column=0, padx=(0, 10), sticky="w")
        self.new_plate = ttk.Entry(edit, width=18, style="Dark.TEntry")
        self.new_plate.grid(row=1, column=1, padx=(0, 10), sticky="w")
        ttk.Button(edit, text="Atualizar placa", command=self.update_plate).grid(row=1, column=2, padx=(0, 8))
        ttk.Button(edit, text="Excluir registro encerrado", command=self.delete_record).grid(row=1, column=3)

    def _build_vacancies_tab(self) -> None:
        self.vacancies_tab = self._tab(self.notebook, "CONFIGURAÇÕES", "settings")
        self._page_heading(self.vacancies_tab, "Configurações do pátio", "Administre setores, posições e vínculos de veículos antigos.", "INFRAESTRUTURA / VAGAS")
        tk.Label(self.vacancies_tab, text="VAGAS ATIVAS", bg=COLORS["bg"], fg=COLORS["yellow"], font=("Consolas", 8, "bold")).pack(anchor="w", pady=(6, 7))
        table_wrap = tk.Frame(self.vacancies_tab, bg=COLORS["panel"], padx=9, pady=9)
        table_wrap.pack(fill="x", pady=(0, 12))
        columns = ("codigo", "setor", "linha", "coluna", "situacao", "placa")
        self.vacancies_tree = ttk.Treeview(table_wrap, columns=columns, show="headings", height=6, style="Dark.Treeview")
        labels = {"codigo": "Vaga", "setor": "Setor", "linha": "Linha", "coluna": "Coluna", "situacao": "Situação", "placa": "Veículo"}
        for col in columns:
            self.vacancies_tree.heading(col, text=labels[col])
            self.vacancies_tree.column(col, width=125, anchor="center")
        self.vacancies_tree.pack(fill="x")

        lower = tk.Frame(self.vacancies_tab, bg=COLORS["bg"])
        lower.pack(fill="x")
        lower.grid_columnconfigure(0, weight=1, uniform="config")
        lower.grid_columnconfigure(1, weight=1, uniform="config")

        assignment = tk.Frame(lower, bg=COLORS["panel"], padx=14, pady=14)
        assignment.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        tk.Label(assignment, text="VINCULAR VEÍCULO SEM VAGA", bg=COLORS["panel"], fg=COLORS["yellow"], font=("Consolas", 8, "bold")).pack(anchor="w", pady=(0, 12))
        self.unassigned_combo = ttk.Combobox(assignment, state="readonly", width=36, style="Dark.TCombobox")
        self.unassigned_combo.pack(anchor="w", fill="x", pady=(0, 8))
        self.assign_vacancy_combo = ttk.Combobox(assignment, state="readonly", width=24, style="Dark.TCombobox")
        self.assign_vacancy_combo.pack(anchor="w", fill="x", pady=(0, 11))
        ttk.Button(assignment, text="Vincular vaga", style="Accent.TButton", command=self.assign_vacancy).pack(anchor="w")

        add = tk.Frame(lower, bg=COLORS["panel"], padx=14, pady=14)
        add.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        tk.Label(add, text="CADASTRAR NOVA VAGA", bg=COLORS["panel"], fg=COLORS["yellow"], font=("Consolas", 8, "bold")).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 12))
        self.new_vacancy_code = ttk.Entry(add, width=13, style="Dark.TEntry")
        self.new_vacancy_sector = ttk.Entry(add, width=10, style="Dark.TEntry")
        self.new_vacancy_row = ttk.Entry(add, width=8, style="Dark.TEntry")
        self.new_vacancy_column = ttk.Entry(add, width=8, style="Dark.TEntry")
        fields = [("CÓDIGO", self.new_vacancy_code), ("SETOR", self.new_vacancy_sector), ("LINHA", self.new_vacancy_row), ("COLUNA", self.new_vacancy_column)]
        for index, (label, widget) in enumerate(fields):
            tk.Label(add, text=label, bg=COLORS["panel"], fg=COLORS["muted"], font=("Consolas", 7, "bold")).grid(row=1, column=index, sticky="w", padx=(0, 7))
            widget.grid(row=2, column=index, sticky="ew", padx=(0, 7), pady=(5, 11))
        ttk.Button(add, text="Adicionar vaga", style="Accent.TButton", command=self.add_vacancy).grid(row=3, column=0, sticky="w")

    def _build_reports_tab(self) -> None:
        self.reports_tab = self._tab(self.notebook, "RELATÓRIOS", "reports")
        self._page_heading(self.reports_tab, "Relatórios operacionais", "Consulte os dados registrados e exporte o histórico em PDF.", "DADOS / EXPORTAÇÃO")
        summary = tk.Frame(self.reports_tab, bg=COLORS["panel"], padx=18, pady=18)
        summary.pack(fill="x", pady=(12, 12))
        self.report_summary = tk.Label(summary, text="Carregando indicadores...", bg=COLORS["panel"], fg=COLORS["text"], font=("Segoe UI Semibold", 11), justify="left", anchor="w")
        self.report_summary.pack(fill="x")
        ttk.Button(self.reports_tab, text="Gerar relatório PDF", style="Accent.TButton", command=self.create_pdf).pack(anchor="w")

    def _page_heading(self, parent: tk.Widget, title: str, subtitle: str, eyebrow: str) -> None:
        tk.Label(parent, text=eyebrow, bg=COLORS["bg"], fg=COLORS["yellow"], font=("Consolas", 8, "bold")).pack(anchor="w", pady=(0, 5))
        tk.Label(parent, text=title, bg=COLORS["bg"], fg=COLORS["text"], font=("Segoe UI Semibold", 22)).pack(anchor="w")
        tk.Label(parent, text=subtitle, bg=COLORS["bg"], fg=COLORS["muted"], font=("Segoe UI", 9)).pack(anchor="w", pady=(3, 15))

    @staticmethod
    def _operation_card(parent: tk.Widget, title: str, description: str) -> tk.Frame:
        card = tk.Frame(parent, bg=COLORS["panel"], highlightthickness=1, highlightbackground=COLORS["line"])
        card.pack(anchor="nw", fill="x", pady=(5, 0))
        header = tk.Frame(card, bg=COLORS["panel2"], padx=18, pady=13)
        header.pack(fill="x")
        tk.Label(header, text=title, bg=COLORS["panel2"], fg=COLORS["yellow"], font=("Consolas", 9, "bold")).pack(anchor="w")
        tk.Label(header, text=description, bg=COLORS["panel2"], fg="#AEB8BA", font=("Segoe UI", 8), wraplength=850, justify="left").pack(anchor="w", pady=(5, 0))
        return card

    # ------------------------------------------------------------------
    # Atualização dos dados e indicadores
    # ------------------------------------------------------------------
    def refresh_all(self) -> None:
        self.refresh_records()
        self.refresh_vacancies()
        self.refresh_unassigned()
        self._draw_selected_details()
        self.refresh_dashboard()
        self._refresh_report_summary()

    def refresh_dashboard(self) -> None:
        if not hasattr(self, "metric_refs"):
            return
        today = datetime.now().strftime("%Y-%m-%d")
        occupied = sum(1 for row in self.records_cache if row.get("status") == "Dentro")
        entries_today = sum(1 for row in self.records_cache if row.get("data") == today)
        exits_today = sum(1 for row in self.records_cache if row.get("data_saida") == today and row.get("saida"))
        revenue_today = sum(float(row.get("valor") or 0) for row in self.records_cache if row.get("data_saida") == today and row.get("saida"))
        self._set_metric("vehicles", str(occupied))
        self._set_metric("entries", str(entries_today))
        self._set_metric("exits", str(exits_today))
        self._set_metric("revenue", f"R$ {revenue_today:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."))
        if hasattr(self, "recent_tree"):
            self._refresh_recent_table()

    def _refresh_report_summary(self) -> None:
        if not hasattr(self, "report_summary"):
            return
        total = len(self.records_cache)
        active = sum(1 for row in self.records_cache if row.get("status") == "Dentro")
        closed = sum(1 for row in self.records_cache if row.get("status") == "Fora")
        total_revenue = sum(float(row.get("valor") or 0) for row in self.records_cache)
        revenue_text = f"R$ {total_revenue:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        self.report_summary.config(text=f"Registros históricos: {total}\nVeículos atualmente no pátio: {active}\nPermanências encerradas: {closed}\nTotal registrado em cobranças: {revenue_text}")

    def _build_recent_events(self) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        for record in self.records_cache:
            rid = int(record["id"])
            plate = record.get("placa") or "—"
            if record.get("data") and record.get("entrada"):
                try:
                    stamp = datetime.strptime(f"{record['data']} {record['entrada']}", "%Y-%m-%d %H:%M:%S")
                except (TypeError, ValueError):
                    stamp = datetime.min
                events.append({"iid": f"{rid}:in", "record_id": rid, "placa": plate, "tipo": "Entrada", "stamp": stamp, "status": "No pátio" if record.get("status") == "Dentro" else "Histórico"})
            if record.get("saida"):
                out_date = record.get("data_saida") or record.get("data")
                try:
                    stamp = datetime.strptime(f"{out_date} {record['saida']}", "%Y-%m-%d %H:%M:%S")
                except (TypeError, ValueError):
                    stamp = datetime.min
                events.append({"iid": f"{rid}:out", "record_id": rid, "placa": plate, "tipo": "Saída", "stamp": stamp, "status": "Concluída"})
        events.sort(key=lambda item: item["stamp"], reverse=True)
        return events

    def _refresh_recent_table(self) -> None:
        if not hasattr(self, "recent_tree"):
            return
        for item in self.recent_tree.get_children():
            self.recent_tree.delete(item)
        self.recent_events_cache = self._build_recent_events()
        visible = self.recent_events_cache[:7]
        for event in visible:
            stamp = event["stamp"]
            date_text = stamp.strftime("%H:%M") if stamp != datetime.min else "—"
            tag = "entrada" if event["tipo"] == "Entrada" else "saida"
            self.recent_tree.insert("", "end", iid=event["iid"], values=(event["placa"], event["tipo"], date_text, event["status"]), tags=(tag,))
        if visible:
            self.recent_empty.place_forget()
        else:
            self.recent_empty.place(relx=0.5, rely=0.53, anchor="center")

    def refresh_vacancies(self) -> None:
        vacancies = self.service.list_vacancies()
        self.vacancies_cache = vacancies
        if hasattr(self, "vacancies_tree"):
            for item in self.vacancies_tree.get_children():
                self.vacancies_tree.delete(item)
        self.vacancy_rows.clear()
        free: list[dict[str, Any]] = []
        for vacancy in vacancies:
            if hasattr(self, "vacancies_tree"):
                self.vacancies_tree.insert("", "end", iid=str(vacancy["id"]), values=(vacancy["codigo"], vacancy["setor"], vacancy["linha"], vacancy["coluna"], vacancy["situacao"], vacancy["placa"] or "—"))
            self.vacancy_rows[str(vacancy["codigo"])] = int(vacancy["id"])
            if vacancy["situacao"] == "Livre":
                free.append(vacancy)
        self.free_vacancies = {str(item["codigo"]): int(item["id"]) for item in free}
        if hasattr(self, "entry_vacancy"):
            self.entry_vacancy["values"] = list(self.free_vacancies)
            if self.entry_vacancy.get() not in self.free_vacancies:
                self.entry_vacancy.set("")
        if hasattr(self, "assign_vacancy_combo"):
            self.assign_vacancy_combo["values"] = list(self.free_vacancies)
            if self.assign_vacancy_combo.get() not in self.free_vacancies:
                self.assign_vacancy_combo.set("")
        if hasattr(self, "entry_availability"):
            self.entry_availability.config(text=f"Vagas livres: {len(free)} de {len(vacancies)}")
        active_ids = {int(item["id"]) for item in vacancies}
        if self.selected_vacancy_id not in active_ids:
            self.selected_vacancy_id = None
        self._draw_patio_map()

    def refresh_records(self) -> None:
        records = self.service.list_records()
        self.records_cache = records
        self.records_by_id = {int(record["id"]): record for record in records}
        if not hasattr(self, "records_tree"):
            return
        for item in self.records_tree.get_children():
            self.records_tree.delete(item)
        query = self.search_var.get().strip().upper() if hasattr(self, "search_var") else ""
        for record in records:
            if query and query not in " ".join(str(record.get(field) or "") for field in ("placa", "vaga", "status", "id")).upper():
                continue
            amount = f"R$ {record['valor']:.2f}" if record["valor"] is not None else "—"
            status = record.get("status") or ""
            self.records_tree.insert("", "end", iid=str(record["id"]), values=(record["id"], record["placa"], record["vaga"] or "—", record["data"] or "", record["entrada"] or "", record["saida"] or "—", amount, status), tags=("active" if status == "Dentro" else "closed",))

    def refresh_unassigned(self) -> None:
        if not hasattr(self, "unassigned_combo"):
            return
        active = self.service.list_active_unassigned()
        self.unassigned_records = {f"#{item['id']} | {item['placa']} | {item['data']} {item['entrada']}": item["id"] for item in active}
        self.unassigned_combo["values"] = list(self.unassigned_records)
        if self.unassigned_combo.get() not in self.unassigned_records:
            self.unassigned_combo.set("")

    # ------------------------------------------------------------------
    # Ações de negócio
    # ------------------------------------------------------------------
    def register_entry(self) -> None:
        try:
            vacancy_code = self.entry_vacancy.get()
            if vacancy_code not in self.free_vacancies:
                raise ParkingError("Selecione uma vaga livre.")
            record_id = self.service.register_entry(self.entry_plate.get(), self.free_vacancies[vacancy_code])
            self.selected_vacancy_id = self.free_vacancies[vacancy_code]
            messagebox.showinfo("Entrada registrada", f"Veículo registrado com sucesso.\nRegistro: {record_id}\nVaga: {vacancy_code}", parent=self.root)
            self.entry_plate.delete(0, tk.END)
            self.entry_vacancy.set("")
            self.refresh_all()
            self.show_page(self.patio_tab)
        except ParkingError as exc:
            messagebox.showerror("Não foi possível registrar", str(exc), parent=self.root)

    def register_exit(self) -> None:
        try:
            result = self.service.register_exit(self.exit_plate.get())
            self.exit_result.config(text=f"Saída registrada | {result['placa']} | Vaga liberada: {result['vaga'] or 'não atribuída'}\nTempo cobrado: {result['horas_cobradas']} hora(s) | Total: R$ {result['valor']:.2f}")
            self.exit_plate.delete(0, tk.END)
            self.refresh_all()
            messagebox.showinfo("Saída registrada", f"Total a pagar: R$ {result['valor']:.2f}", parent=self.root)
            self.show_page(self.patio_tab)
        except ParkingError as exc:
            messagebox.showerror("Não foi possível registrar a saída", str(exc), parent=self.root)

    def on_record_select(self, _event: object = None) -> None:
        selected = self.records_tree.selection()
        if not selected:
            return
        record_id = selected[0]
        self.record_id.configure(state="normal")
        self.record_id.delete(0, tk.END)
        self.record_id.insert(0, record_id)
        self.record_id.configure(state="readonly")
        values = self.records_tree.item(record_id, "values")
        self.new_plate.delete(0, tk.END)
        self.new_plate.insert(0, values[1])

    def _selected_record_id(self) -> int:
        value = self.record_id.get().strip()
        if not value.isdigit():
            raise ParkingError("Selecione um registro na tabela.")
        return int(value)

    def update_plate(self) -> None:
        try:
            self.service.update_plate(self._selected_record_id(), self.new_plate.get())
            messagebox.showinfo("Registro atualizado", "A placa foi atualizada.", parent=self.root)
            self.refresh_all()
        except ParkingError as exc:
            messagebox.showerror("Não foi possível atualizar", str(exc), parent=self.root)

    def delete_record(self) -> None:
        try:
            record_id = self._selected_record_id()
            if not messagebox.askyesno("Confirmar exclusão", "Excluir este registro encerrado?", parent=self.root):
                return
            self.service.delete_record(record_id)
            self.record_id.configure(state="normal")
            self.record_id.delete(0, tk.END)
            self.record_id.configure(state="readonly")
            self.new_plate.delete(0, tk.END)
            self.refresh_all()
        except ParkingError as exc:
            messagebox.showerror("Não foi possível excluir", str(exc), parent=self.root)

    def assign_vacancy(self) -> None:
        try:
            record_label = self.unassigned_combo.get()
            vacancy_code = self.assign_vacancy_combo.get()
            if record_label not in self.unassigned_records:
                raise ParkingError("Selecione um veículo sem vaga.")
            if vacancy_code not in self.free_vacancies:
                raise ParkingError("Selecione uma vaga livre.")
            self.service.assign_vacancy(self.unassigned_records[record_label], self.free_vacancies[vacancy_code])
            self.refresh_all()
            messagebox.showinfo("Vaga vinculada", "O veículo foi associado à vaga selecionada.", parent=self.root)
        except ParkingError as exc:
            messagebox.showerror("Não foi possível vincular", str(exc), parent=self.root)

    def add_vacancy(self) -> None:
        try:
            code = self.new_vacancy_code.get()
            sector = self.new_vacancy_sector.get()
            row = int(self.new_vacancy_row.get())
            column = int(self.new_vacancy_column.get())
            self.service.create_vacancy(code, sector, row, column)
            for field in (self.new_vacancy_code, self.new_vacancy_sector, self.new_vacancy_row, self.new_vacancy_column):
                field.delete(0, tk.END)
            self.refresh_all()
            messagebox.showinfo("Vaga cadastrada", "A nova vaga foi adicionada.", parent=self.root)
        except ValueError:
            messagebox.showerror("Dados inválidos", "Linha e coluna devem ser números inteiros.", parent=self.root)
        except ParkingError as exc:
            messagebox.showerror("Não foi possível cadastrar", str(exc), parent=self.root)

    def create_pdf(self) -> None:
        try:
            path = generate_pdf(self.service.list_records(), BASE_DIR / "relatorio_estacionamento.pdf")
            messagebox.showinfo("Relatório gerado", f"Arquivo criado em:\n{path}", parent=self.root)
        except RuntimeError as exc:
            messagebox.showerror("Dependência ausente", str(exc), parent=self.root)
        except OSError as exc:
            messagebox.showerror("Erro ao gerar relatório", str(exc), parent=self.root)

    def close(self) -> None:
        if self._clock_job:
            try:
                self.root.after_cancel(self._clock_job)
            except tk.TclError:
                pass
        try:
            self.patio_canvas.unbind_all("<MouseWheel>")
        except (AttributeError, tk.TclError):
            pass
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    ParkingApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
