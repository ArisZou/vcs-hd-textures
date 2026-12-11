# GTA: Vice City Stories (PS2) — HD Texture Pack (WIP)

An in-progress `4x` AI-remastered **BC7 DDS** texture replacement pack for **Grand Theft Auto: Vice City Stories** on **PCSX2** (**NTSC-U `SLUS-21590` only**).

> **Status (`v0.1-wip`):** Early work-in-progress build containing **735** remastered BC7 DDS textures covering explored districts. Unvisited areas and interiors still display original PS2 textures.

## Download

Grab the latest `.zip` archive from the **[Releases](../../releases)** page.

## Installation

1. Confirm your ISO is the NTSC-U build (`SLUS-21590`): right-click the game in PCSX2 -> **Properties -> Summary -> Serial**.
2. Extract the release `.zip` directly into your PCSX2 `textures` folder:
   - **Windows:** `...\PCSX2\textures\`
   - **Linux (native):** `~/.config/PCSX2/textures/`
   - **Linux (Flatpak / Steam Deck):** `~/.var/app/net.pcsx2.PCSX2/config/PCSX2/textures/`
3. Confirm the extracted path ends with `textures/SLUS-21590/replacements/` containing `.dds` files directly inside (not nested inside an extra `SLUS-21590/` subfolder).
4. Open **Game Properties -> Graphics -> Texture Replacement** and enable **Load Textures**.

## Recommended PCSX2 Settings

| Setting | Recommended Value | Notes |
| :--- | :--- | :--- |
| **Load Textures** | **On** | Required to activate replacement textures. |
| **Precache Textures** | **On** (for `v0.1-wip`) | Preloads the ~135 MB pack cleanly at boot; switch to **Precache Off** + **Async Texture Loading On** once future releases grow past ~1–2 GB. |
| **Internal Resolution** | **3x Native (1080p)+** | Needed to resolve the `4x` texture detail clearly. |
| **Anisotropic Filtering** | **16x** | Reduces grazing-angle blur on roads and flat ground. |
| **Texture Filtering** | **Bilinear (PS2)** or **Bilinear (Forced excluding sprite)** | Smooths world surfaces without introducing 2D sprite seams. |
| **Mipmapping** | **Off** (or test **Basic**) | Current `.dds` files are single-level BC7 without mipmap chains. |

*Tip:* Bind **Toggle Texture Replacements** (`F10`) and **Reload Texture Replacements** (`F11`) under PCSX2 Hotkeys to compare vanilla vs. remastered live in-game.

## Tools & Pipeline

- **Texture Dumping & Matching:** PCSX2 `SLUS-21590` live dumps matched against extracted game textures using Python 3 (`ProcessPoolExecutor` + Pillow, `16x16` thumbnail pre-filter and full-resolution RGB `MAD <= 6.0`).
- **Remastering:** Google GenAI Batch API (`models/gemini-nano-banana-3`) at `4x` target resolution.
- **PS2 Alpha Handling:** Original alpha channels are re-attached at `4x` and rescaled to PS2 Graphics Synthesizer `0–128` half-alpha range wherever the corresponding dump uses `max_alpha <= 128`.
- **Compression:** Encoded to GPU-native **BC7 DDS** via `bc7enc_rdo` to cut disk/VRAM footprint and speed up PCSX2 loading.

## Known Limitations (`v0.1-wip`)

- **Partial coverage:** 735 textures replaced so far; additional batches are planned.
- **Unfiltered edge cases:** Heuristic exclusion filters are disabled in this build so rendering edge cases can be tracked and addressed in code; occasional HUD/minimap, additive particle, or thin alpha-cutout quirks may appear.
- **No mipmaps yet:** Minor shimmering may appear on distant high-contrast textures until mipmap generation is added.
- **Vanilla terrain UV stretching:** Certain perimeter lawns (such as behind Hyman Memorial Stadium) have stretched UV coordinates baked into the PS2 map geometry and cannot be fixed by textures alone.

## License & Disclaimer

- **Scripts & Documentation:** Licensed under the [GNU General Public License v3.0](LICENSE).
- **Texture Pack Assets:** Unofficial, non-commercial fan project for *Grand Theft Auto: Vice City Stories* (PS2, `SLUS-21590`). No original game executables, ISOs, or unedited Rockstar Games files are included; users must supply their own legal copy of the game. All original trademarks and copyrights belong to their respective owners.
