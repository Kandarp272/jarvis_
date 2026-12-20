"""Veridic 1.0 Plugin: Interactive AR / 3D Science Simulation & Holographic Concept Projector.

Provides smart classroom projection of interactive, hardware-accelerated 3D STEM models:
- Human Heart anatomy, rhythmic heartbeat pulse (72 BPM), oxygenated/deoxygenated blood flow particles,
  and cross-section ventricle dissection.
- DNA Double Helix with Watson-Crick base pairing (A=T, G≡C) and helicase uncoiling simulation.
- Solar System with Keplerian planetary orbits, Sun corona flares, and Saturn rings.
- AC/DC Electric Motor with permanent magnets, copper armature coil, Lorentz force vectors,
  split-ring commutator sparks, and Fleming's Left Hand Rule HUD.
- Rutherford-Bohr Atomic Structure with proton/neutron nucleus, quantum electron orbitals (K, L shells),
  and photon excitation/emission wave packets.
- Human Brain cerebral cortex lobes (Frontal, Parietal, Temporal, Occipital, Cerebellum) and neural synaptic firing.
- Plant Cell with cellulosic wall, central turgor vacuole, chloroplasts, and mitochondria.

Full voice control:
- Topic switching: "Human heart ka 3D model project karo", "Show DNA double helix in 3D"
- View manipulation: "Rotate left/right", "Zoom in/out"
- Dissection: "Explode view", "Cross-section dikhao"
- Annotations: "Toggle labels", "Wireframe mode on karo"
- Playback: "Pause animation", "Resume simulation", "Close 3D projector"
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Optional

PLUGIN = {
    "name": "ar_3d_concept_projector",
    "description": (
        "Interactive 3D Science Simulation & Holographic Concept Projector for Smart Classrooms. "
        "Projects interactive 3D animated simulations onto the Smart Board / display for complex STEM topics: "
        "Human Heart anatomy & blood flow, DNA double helix base pairing, Solar System planetary mechanics, "
        "Electric Motor with Fleming's left hand rule, Rutherford-Bohr Atom structure & quantum jumps, "
        "Human Brain & neural synaptic firing, Plant Cell biology, and custom STEM concepts. "
        "Supports voice commands to project topic, rotate view, zoom, explode/cross-section view, "
        "pause/play animation, and toggle scientific annotations. "
        "Triggered when the user says 'project human heart in 3D', '3D model dikhao', "
        "'solar system ka 3D simulation chalu karo', 'DNA double helix project karo', "
        "'electric motor simulation dikhao', 'atom structure 3D me dikhao', 'zoom in', 'explode view', "
        "'cross section dikhao', or 'band karo 3D projector'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": (
                    "Projector action: 'project' (open/switch topic simulation), 'rotate' (rotate camera), "
                    "'zoom' (zoom in or out), 'explode' (toggle cross-section/exploded parts), "
                    "'play' (resume animation), 'pause' (pause animation), 'labels' (toggle annotation pins), "
                    "'wireframe' (toggle holographic wireframe mode), 'list' (list available simulations), "
                    "'close' (close projection window)."
                ),
                "enum": [
                    "project",
                    "rotate",
                    "zoom",
                    "explode",
                    "play",
                    "pause",
                    "labels",
                    "wireframe",
                    "list",
                    "close",
                ],
            },
            "topic": {
                "type": "STRING",
                "description": (
                    "Topic or simulation name to project: 'human_heart', 'dna_helix', 'solar_system', "
                    "'electric_motor', 'atom_structure', 'human_brain', 'plant_cell', or any science topic."
                ),
            },
            "direction": {
                "type": "STRING",
                "description": "Direction for rotation or zoom: 'in', 'out', 'left', 'right', 'up', 'down'.",
            },
            "speed": {
                "type": "STRING",
                "description": "Simulation speed multiplier, e.g. '0.5', '1', '2', '5'.",
            },
        },
        "required": ["action"],
    },
}

SERVER_PORT = 8765
BASE_DIR = Path(__file__).resolve().parent.parent
SIM_DIR = BASE_DIR / "memory" / "simulations"
ASSETS_DIR = SIM_DIR / "assets"

# Global state for web app synchronization
_LOCK = threading.Lock()
_PROJECTOR_STATE = {
    "command_id": 1,
    "action": "project",
    "topic": "human_heart",
    "direction": "",
    "speed": "1.0",
    "timestamp": time.time(),
}

_SERVER_INSTANCE: Optional[HTTPServer] = None
_SERVER_THREAD: Optional[threading.Thread] = None


class ProjectorHTTPHandler(BaseHTTPRequestHandler):
    """Handles static files, 3D assets, and live voice command polling."""

    def log_message(self, format, *args):
        # Keep console clean
        pass

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        path = url.path.rstrip("/")

        if path in ("", "/index.html"):
            index_path = SIM_DIR / "index.html"
            if index_path.exists():
                content = index_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return

        elif path == "/assets/three.min.js":
            file_path = ASSETS_DIR / "three.min.js"
            if file_path.exists():
                content = file_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/javascript; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return

        elif path == "/assets/OrbitControls.js":
            file_path = ASSETS_DIR / "OrbitControls.js"
            if file_path.exists():
                content = file_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/javascript; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return

        elif path == "/api/command":
            with _LOCK:
                payload = json.dumps(_PROJECTOR_STATE).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        elif path == "/api/status":
            with _LOCK:
                status_dict = {
                    "online": True,
                    "topic": _PROJECTOR_STATE.get("topic", "human_heart"),
                    "command_id": _PROJECTOR_STATE.get("command_id", 0),
                }
                payload = json.dumps(status_dict).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        # 404 fallback
        self.send_response(404)
        self.end_headers()


def _ensure_server_running() -> bool:
    """Starts background daemon HTTP server if not already active."""
    global _SERVER_INSTANCE, _SERVER_THREAD
    if _SERVER_INSTANCE is not None:
        return True

    try:
        server = HTTPServer(("127.0.0.1", SERVER_PORT), ProjectorHTTPHandler)
        _SERVER_INSTANCE = server
        t = threading.Thread(target=server.serve_forever, daemon=True, name="Veridic 1.0-3D-Projector-Server")
        _SERVER_THREAD = t
        t.start()
        time.sleep(0.08)
        return True
    except OSError:
        # Port might already be bound by a previous instance
        return True
    except Exception as e:
        print(f"[3D Projector] Server init error: {e}")
        return False


def _normalize_topic(raw_topic: str) -> str:
    """Resolves natural language or Hindi topic synonyms to registered 3D models."""
    t = str(raw_topic or "").strip().lower()
    if not t:
        return "human_heart"

    # Heart
    if any(k in t for k in ("heart", "dil", "cardiac", "circulation", "hriday", "blood")):
        return "human_heart"
    # DNA
    elif any(k in t for k in ("dna", "helix", "gene", "genetic", "nucleotide", "chromosome")):
        return "dna_helix"
    # Solar System
    elif any(k in t for k in ("solar", "planet", "space", "sun", "earth", "graha", "orbit", "mars", "saturn")):
        return "solar_system"
    # Electric Motor
    elif any(k in t for k in ("motor", "dynamo", "armature", "fleming", "lorentz", "magnetic")):
        return "electric_motor"
    # Atom Structure
    elif any(k in t for k in ("atom", "electron", "bohr", "rutherford", "nucleus", "parmanu", "proton", "orbital")):
        return "atom_structure"
    # Brain
    elif any(k in t for k in ("brain", "dimag", "neuron", "synapse", "neural", "cortex", "cerebrum")):
        return "human_brain"
    # Plant Cell
    elif any(k in t for k in ("cell", "plant", "koshika", "chloroplast", "vacuole", "cytology", "biology")):
        return "plant_cell"

    return t


def _focus_or_close_projector_window(close: bool = False) -> bool:
    """Finds browser window containing the 3D projector and focuses or closes it."""
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        target_hwnds = []

        def enum_cb(hwnd, lparam):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buff = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buff, length + 1)
                    title = buff.value.lower()
                    if "veridic ar 3d" in title or "concept projector" in title or f"localhost:{SERVER_PORT}" in title:
                        target_hwnds.append(hwnd)
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)

        if target_hwnds:
            hwnd = target_hwnds[0]
            if close:
                user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
                return True
            else:
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
                return True
    except Exception:
        pass
    return False


def run(parameters: dict, player=None, session_memory=None) -> str:
    """Execute 3D concept projector voice commands."""
    raw_action = str(parameters.get("action", "project")).strip().lower()
    raw_topic = str(parameters.get("topic", "")).strip()
    direction = str(parameters.get("direction", "")).strip().lower()
    speed = str(parameters.get("speed", "1.0")).strip()

    # Normalize action aliases
    if raw_action in ("project", "show", "open", "launch", "chalu", "dikhao", "start"):
        action = "project"
    elif raw_action in ("rotate", "turn", "ghuma", "pan"):
        action = "rotate"
    elif raw_action in ("zoom", "bada", "chhota", "pass", "door"):
        action = "zoom"
    elif raw_action in ("explode", "dissect", "cross_section", "cutaway", "kholo", "alag"):
        action = "explode"
    elif raw_action in ("labels", "annotations", "names", "naam"):
        action = "labels"
    elif raw_action in ("wireframe", "xray", "skeleton"):
        action = "wireframe"
    elif raw_action in ("pause", "stop", "rok", "roko"):
        action = "pause"
    elif raw_action in ("play", "resume", "continue", "aage"):
        action = "play"
    elif raw_action in ("close", "exit", "quit", "band"):
        action = "close"
    elif raw_action in ("list", "all", "sare", "help"):
        action = "list"
    else:
        action = raw_action

    topic = _normalize_topic(raw_topic)
    _ensure_server_running()

    result_text = ""

    try:
        if action == "project":
            with _LOCK:
                _PROJECTOR_STATE["command_id"] += 1
                _PROJECTOR_STATE["action"] = "project"
                _PROJECTOR_STATE["topic"] = topic
                _PROJECTOR_STATE["timestamp"] = time.time()

            # Attempt to bring open window to front or launch browser
            focused = _focus_or_close_projector_window(close=False)
            if not focused:
                webbrowser.open_new(f"http://127.0.0.1:{SERVER_PORT}/?topic={topic}")

            display_name = topic.replace("_", " ").title()
            result_text = f"Holographic 3D simulation of {display_name} projected onto the Smart Board, Sir."

        elif action == "rotate":
            dir_val = direction if direction in ("left", "right", "up", "down") else "left"
            with _LOCK:
                _PROJECTOR_STATE["command_id"] += 1
                _PROJECTOR_STATE["action"] = "rotate"
                _PROJECTOR_STATE["direction"] = dir_val
                _PROJECTOR_STATE["timestamp"] = time.time()
            _focus_or_close_projector_window(close=False)
            result_text = f"Rotating 3D camera view to the {dir_val}, Sir."

        elif action == "zoom":
            zoom_dir = "in" if any(k in direction for k in ("in", "pass", "bada")) else "out"
            with _LOCK:
                _PROJECTOR_STATE["command_id"] += 1
                _PROJECTOR_STATE["action"] = "zoom"
                _PROJECTOR_STATE["direction"] = zoom_dir
                _PROJECTOR_STATE["timestamp"] = time.time()
            _focus_or_close_projector_window(close=False)
            result_text = f"Zooming camera {zoom_dir} on the 3D model, Sir."

        elif action == "explode":
            with _LOCK:
                _PROJECTOR_STATE["command_id"] += 1
                _PROJECTOR_STATE["action"] = "explode"
                _PROJECTOR_STATE["timestamp"] = time.time()
            _focus_or_close_projector_window(close=False)
            result_text = "Cross-section dissection and exploded parts view toggled, Sir."

        elif action == "labels":
            with _LOCK:
                _PROJECTOR_STATE["command_id"] += 1
                _PROJECTOR_STATE["action"] = "labels"
                _PROJECTOR_STATE["timestamp"] = time.time()
            _focus_or_close_projector_window(close=False)
            result_text = "Scientific component annotation labels toggled on the 3D display, Sir."

        elif action == "wireframe":
            with _LOCK:
                _PROJECTOR_STATE["command_id"] += 1
                _PROJECTOR_STATE["action"] = "wireframe"
                _PROJECTOR_STATE["timestamp"] = time.time()
            _focus_or_close_projector_window(close=False)
            result_text = "Holographic wireframe rendering mode toggled, Sir."

        elif action == "pause":
            with _LOCK:
                _PROJECTOR_STATE["command_id"] += 1
                _PROJECTOR_STATE["action"] = "pause"
                _PROJECTOR_STATE["timestamp"] = time.time()
            result_text = "3D simulation animation paused, Sir."

        elif action == "play":
            with _LOCK:
                _PROJECTOR_STATE["command_id"] += 1
                _PROJECTOR_STATE["action"] = "play"
                _PROJECTOR_STATE["timestamp"] = time.time()
            result_text = "Resuming 3D simulation animation, Sir."

        elif action == "close":
            with _LOCK:
                _PROJECTOR_STATE["command_id"] += 1
                _PROJECTOR_STATE["action"] = "close"
                _PROJECTOR_STATE["timestamp"] = time.time()
            _focus_or_close_projector_window(close=True)
            result_text = "3D Holographic Concept Projector closed, Sir."

        elif action == "list":
            result_text = (
                "Available 3D Holographic simulations include: Human Heart anatomy with blood flow, "
                "DNA Double Helix with base pairs, Solar System with planetary orbits, "
                "DC Electric Motor with Fleming's Left Hand Rule, Rutherford-Bohr Atom structure, "
                "Human Brain neural synapses, and Plant Cell biology, Sir."
            )

        else:
            result_text = f"Sir, unrecognized 3D projector command: {action}."

    except Exception as e:
        result_text = f"Sir, 3D concept projector encountered an issue: {e}"

    if player:
        try:
            player.write_log(f"Veridic 1.0: {result_text}")
        except Exception:
            pass

    return result_text
