"""Turning measurements into settings you can actually go and change."""

from __future__ import annotations

from .config import HUM_WARN_DB, TARGET_PEAK_DBFS
from .devices import Mic
from .ui import BOLD, RED, YELLOW, color

# Matched against the device name + description, first hit wins.
DEVICE_HINTS: list[tuple[tuple[str, ...], str, list[str]]] = [
    (("scarlett", "focusrite", "audiobox", "behringer", "umc", "motu", "audient",
      "clarett", "presonus", "steinberg", "ur22"), "audio interface", [
        ("Set the level with the interface's gain knob, not software — its preamp "
         "is quieter than a software boost."),
        ("Condenser mic? +48V phantom on. Dynamic mic (SM7B, RE20)? +48V off, and "
         "expect to run the gain near maximum."),
        "Use the direct-monitor knob for zero-latency headphone monitoring.",
    ]),
    (("yeti", "snowball", "quadcast", "blue microphones", "at2020usb", "samson",
      "razer seiren", "elgato wave"), "USB mic", [
        ("These are side-address: talk into the front face (the side with the "
         "badge), not the top."),
        ("If it has a pattern switch, use cardioid — it rejects the room and your "
         "keyboard."),
        ("Keep it off the desk on a boom or shock mount; the desk transmits every "
         "keystroke."),
    ]),
    (("webcam", "camera", "logitech c9", "brio"), "webcam mic", [
        "Fixed gain and a metre away from you — fine for calls, not for recording.",
        "Point the camera so you're on-axis, and get the desk fan out of its way.",
    ]),
    (("bluez", "headset", "handsfree", "hfp", "hsp", "bluetooth"), "Bluetooth headset", [
        ("In headset (HFP/HSP) mode Bluetooth caps the mic at a low sample rate, "
         "which is why it sounds thin — that's the protocol, not the mic."),
        "Anything else here will beat it for recording; keep it for calls.",
    ]),
    (("pci", "built-in", "internal", "analog-stereo"), "onboard jack", [
        ("Onboard preamps sit next to the rest of the motherboard and pick up its "
         "electrical noise. Expect a high noise floor."),
        ("If this is a plug-in mic, try the front-panel jack vs the rear — they're "
         "often wired to different, differently noisy, headers."),
    ]),
]


def device_hint(mic: Mic) -> tuple[str, list[str]]:
    haystack = f"{mic.name} {mic.description}".lower()
    for keywords, label, tips in DEVICE_HINTS:
        if any(k in haystack for k in keywords):
            return label, tips
    return "", []


def level_warnings(m: dict) -> list[tuple[str, str]]:
    """Problems worth flagging straight after a take, while it's easy to redo."""
    notes = []
    if m.get("peak_dbfs", 0) < -45:
        notes.append((RED, "nearly silent — muted, or is something else on this input?"))
    elif m.get("clipped_pct", 0) > 0.05:
        notes.append((RED, f"clipping on {m['clipped_pct']:.1f}% of samples — cut the gain"))
    elif m.get("peak_dbfs", 0) > -3:
        notes.append((YELLOW, f"peaks at {m['peak_dbfs']:.1f} dBFS, close to clipping"))
    elif m.get("peak_dbfs", 0) < -30:
        notes.append((YELLOW, f"quiet ({m['peak_dbfs']:.1f} dBFS peak) — raise the gain"))
    if m.get("hum_db", 0) > HUM_WARN_DB:
        notes.append((YELLOW, f"{m['hum_db']:.0f} dB of mains hum above the noise floor"))
    return notes


def recommend(mic: Mic) -> list[str]:
    """Concrete, measurement-driven settings for one microphone."""
    m = mic.metrics
    tips: list[str] = []

    peak = m.get("peak_dbfs", 0.0)
    delta = TARGET_PEAK_DBFS - peak
    if m.get("clipped_pct", 0) > 0.05:
        tips.append(f"Gain: clipped on {m['clipped_pct']:.1f}% of samples. Cut the input "
                    f"by at least {abs(delta):.0f} dB — clipping is unrecoverable.")
    elif abs(delta) >= 3:
        direction = "raise" if delta > 0 else "lower"
        tips.append(f"Gain: peaks hit {peak:.1f} dBFS; {direction} the input by "
                    f"~{abs(delta):.0f} dB to land near {TARGET_PEAK_DBFS:.0f} dBFS.")
        tips.append(f"  pactl set-source-volume {mic.name} {delta:+.0f}dB")
    else:
        tips.append(f"Gain: peaks at {peak:.1f} dBFS — in the right range, leave it.")

    if mic.volume_percent is not None and mic.volume_percent > 100:
        tips.append(f"Software volume is at {mic.volume_percent:.0f}%. Above 100% is a "
                    "digital boost that raises hiss as much as voice; drop it to 100% "
                    "and make up the difference with hardware gain.")

    snr = m.get("snr_db", 0.0)
    if snr < 20:
        tips.append(f"Noise: SNR is only {snr:.0f} dB. Halve your distance to the mic — "
                    "that buys about 6 dB — before touching any gain.")
    elif snr < 35:
        tips.append(f"Noise: SNR {snr:.0f} dB is workable but not clean. Move closer and "
                    "silence fans before reaching for noise suppression.")
    else:
        tips.append(f"Noise: SNR {snr:.0f} dB — clean. No noise suppression needed.")

    if m.get("hum_db", 0) > HUM_WARN_DB:
        tips.append(f"Hum: {m['hum_db']:.0f} dB of 50/60 Hz buzz. Move the cable away from "
                    "power bricks and monitors, and try another USB port — a powered hub "
                    "often fixes ground-loop hum.")

    if abs(m.get("dc_offset", 0.0)) > 0.002:
        tips.append("A DC offset is present; a high-pass filter around 80 Hz removes it "
                    "along with desk rumble.")

    centroid = m.get("centroid_hz", 0.0)
    if 0 < centroid < 1400:
        tips.append(f"Tone: dull ({centroid:.0f} Hz centroid). Check you're on-axis and not "
                    "talking into the back or the side of the capsule.")
    elif centroid > 4200:
        tips.append(f"Tone: thin and bright ({centroid:.0f} Hz centroid). Move closer — "
                    "proximity effect will fill in the low end.")

    if "16000hz" in mic.spec.lower().replace(" ", ""):
        tips.append("This device runs at 16 kHz, so it physically cannot reproduce "
                    "anything above 8 kHz. That ceiling caps how good it can sound.")

    _, device_tips = device_hint(mic)
    tips.extend(device_tips)
    return tips


def guide() -> str:
    return f"""
{color('MIC POSITIONING AND LEVEL SETTING', BOLD)}

{color('Distance', BOLD)}
  Large-diaphragm condenser (Yeti, AT2020, NT1)   15-20 cm — about a hand span
  Dynamic broadcast mic (SM7B, RE20, PodMic)      2-8 cm — these want to be close
  Headset boom                                    2-3 cm, at the corner of your mouth

  Halving the distance gains roughly 6 dB of voice over the room. Distance is the
  biggest lever you have, and it beats every software setting.

{color('Angle', BOLD)}
  Talk across the capsule, not straight into it — aim 15-30° off-axis, or put the
  mic slightly above your nose or below your chin, angled back at your mouth. Your
  breath then passes the diaphragm instead of hitting it, killing most plosives
  before they happen.

  Know which way your mic faces. Side-address mics (most USB condensers) listen
  through the front face, not the top — talking into the top of a Yeti is the most
  common cause of "my expensive mic sounds bad".

{color('The room', BOLD)}
  A bare wall behind you reflects your voice back into the mic about 10 ms late,
  which is what "boxy" or "hollow" means. Put something soft behind you, avoid
  corners, and don't sit dead-centre between parallel walls.

  Keep the mic off the desk — a boom or shock mount. A desk transmits every
  keystroke into the capsule and bounces your voice back up into it. Point the
  mic's dead side (the back, on a cardioid) at your PC fans.

{color('Levels', BOLD)}
  Speech peaks     -12 to -6 dBFS      headroom for a laugh or a raised voice
  Noise floor      below -60 dBFS      quieter is better
  SNR              40 dB+ is clean; under 20 dB is a problem

  Never let peaks touch 0 dBFS. Digital clipping is not recoverable, while a
  slightly quiet recording is trivially fixed later.

{color('Gain staging', BOLD)}
  Raise gain as early in the chain as possible: the mic or interface preamp first,
  software volume last. Keep the software input at 100% and never above — anything
  over 100% is a digital multiply that lifts the hiss by exactly as much as the
  voice. Running a quiet dynamic mic near maximum gain is normal.

{color('Monitoring', BOLD)}
  Headphones, always. Speakers bleed into the mic, colour the comparison, and on a
  live input they will feed back.

{color('Common complaints', BOLD)}
  Popping Ps          go off-axis; pop filter 5-8 cm out
  Harsh S sounds      move slightly off-axis; a de-esser is the last resort
  Boomy / muddy       back off a few cm (that's proximity effect), or high-pass at 80 Hz
  Thin / distant      get closer before adding any EQ
  Hollow / echoey     the room, not the mic — add soft furnishings
  Hiss                gain raised too late in the chain, or you're too far away
  Hum / buzz          ground loop — reroute cables, try a powered USB hub
"""
