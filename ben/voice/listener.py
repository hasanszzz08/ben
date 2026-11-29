"""Voice listener and Text-to-Speech (TTS) module for BEN — Phase 7 & Phase 8.

Uses:
- SpeechRecognition for microphone input, codeword detection, and Push-to-Talk STT
- pyttsx3 for offline text-to-speech feedback with immediate playback cancellation
- Fuzzy matching to reliably detect "hello ben aslamlyekum" or variations
- Thread-safe voice configuration state shared with FastAPI voice endpoints
"""

import asyncio
import difflib
import re
import threading
from typing import Any, Dict, Optional

from ben.utils.logger import logger

# Lazy load or gracefully fallback for audio dependencies
try:
    import speech_recognition as sr
except ImportError:
    sr = None

try:
    import pyttsx3
except ImportError:
    pyttsx3 = None

_tts_lock = threading.Lock()
_config_lock = threading.Lock()
_stop_speech_event = threading.Event()
_active_engine: Any = None
_is_speaking: bool = False

_voice_config: Dict[str, Any] = {
    "tts_enabled": True,
    "stt_enabled": True,
    "muted": False,
    "rate": 175,
    "volume": 0.9,
    "language": "en-US",
}


def get_voice_config() -> Dict[str, Any]:
    """Return a copy of the current voice configuration and runtime capabilities."""
    with _config_lock:
        cfg = dict(_voice_config)
    cfg["has_tts_backend"] = pyttsx3 is not None
    cfg["has_stt_backend"] = sr is not None
    cfg["is_speaking"] = _is_speaking
    return cfg


def update_voice_config(
    tts_enabled: Optional[bool] = None,
    stt_enabled: Optional[bool] = None,
    muted: Optional[bool] = None,
    rate: Optional[int] = None,
    volume: Optional[float] = None,
    language: Optional[str] = None,
) -> Dict[str, Any]:
    """Update voice configuration settings in a thread-safe manner."""
    with _config_lock:
        if tts_enabled is not None:
            _voice_config["tts_enabled"] = bool(tts_enabled)
        if stt_enabled is not None:
            _voice_config["stt_enabled"] = bool(stt_enabled)
        if muted is not None:
            _voice_config["muted"] = bool(muted)
        if rate is not None:
            _voice_config["rate"] = max(80, min(300, int(rate)))
        if volume is not None:
            _voice_config["volume"] = max(0.0, min(1.0, float(volume)))
        if language is not None and language.strip():
            _voice_config["language"] = language.strip()[:20]

        should_stop = _voice_config["muted"] or not _voice_config["tts_enabled"]

    if should_stop:
        stop_speaking()

    return get_voice_config()


def stop_speaking() -> bool:
    """Immediately stop any active TTS speech playback (Emergency Stop)."""
    global _is_speaking
    _stop_speech_event.set()
    stopped = False
    engine = _active_engine
    if engine is not None:
        try:
            engine.stop()
            stopped = True
        except Exception as exc:
            logger.debug(f"Could not stop pyttsx3 engine directly: {exc}")
    _is_speaking = False
    logger.info("[TTS STOP]: Speech playback cancelled.")
    return stopped or True


def fuzzy_match_codeword(transcript: str, target: str = "aslamlyekum", threshold: float = 0.65) -> bool:
    """Check if spoken transcript contains the codeword using fuzzy matching."""
    if not transcript:
        return False

    clean_text = re.sub(r"[^\w\s]", "", transcript.lower()).strip()
    clean_target = re.sub(r"[^\w\s]", "", target.lower()).strip()

    # Exact or substring match
    if clean_target in clean_text:
        return True

    # Known common phonetic variations for "aslamlyekum"
    phonetic_variants = [
        "aslamlyekum",
        "aslamlekum",
        "assalamualaykum",
        "assalam",
        "aslam",
        "alaykum",
        "alekum",
        "hello ben aslamlyekum",
        "aslamlykum",
    ]
    for variant in phonetic_variants:
        if variant in clean_text:
            return True

    # Fuzzy sequence ratio on words and n-grams
    words = clean_text.split()
    for word in words:
        ratio = difflib.SequenceMatcher(None, word, clean_target).ratio()
        if ratio >= threshold:
            return True

    # Compare entire string ratio
    full_ratio = difflib.SequenceMatcher(None, clean_text, f"hello ben {clean_target}").ratio()
    if full_ratio >= threshold:
        return True

    return False


def _sync_listen(codeword: str = "aslamlyekum", timeout_seconds: int = 5) -> bool:
    """Listen to microphone synchronously for codeword."""
    if sr is None:
        logger.warning("SpeechRecognition not installed. Voice detection unavailable.")
        return False

    recognizer = sr.Recognizer()
    recognizer.energy_threshold = 300
    recognizer.dynamic_energy_threshold = True

    try:
        # Check if microphone is available
        with sr.Microphone() as source:
            logger.info("Listening for voice codeword 'aslamlyekum'...")
            recognizer.adjust_for_ambient_noise(source, duration=0.5)
            try:
                audio = recognizer.listen(source, timeout=timeout_seconds, phrase_time_limit=5)
            except sr.WaitTimeoutError:
                logger.debug("Voice listening timed out with no speech detected.")
                return False

            try:
                transcript = recognizer.recognize_google(audio)
                logger.info(f"Speech heard: '{transcript}'")
                detected = fuzzy_match_codeword(transcript, codeword)
                if detected:
                    logger.info("Codeword 'aslamlyekum' detected successfully!")
                return detected
            except sr.UnknownValueError:
                logger.debug("Speech was unintelligible.")
                return False
            except Exception as e:
                logger.warning(f"Speech recognition service error: {e}")
                return False

    except (OSError, AttributeError) as mic_err:
        logger.warning(f"Microphone device error: {mic_err}. (Simulating test mode if no hardware mic connected)")
        return False
    except Exception as exc:
        logger.error(f"Voice listener error: {exc}")
        return False


def _sync_transcribe(
    timeout_seconds: int = 6,
    phrase_time_limit: int = 12,
    language: Optional[str] = None,
) -> Dict[str, Any]:
    """Listen once on microphone and return Speech-to-Text transcript for Push-to-Talk."""
    cfg = get_voice_config()
    if not cfg.get("stt_enabled", True):
        return {"success": False, "transcript": "", "error": "Speech-to-Text is disabled."}

    if sr is None:
        return {"success": False, "transcript": "", "error": "SpeechRecognition library is not installed."}

    lang = language or cfg.get("language", "en-US")
    recognizer = sr.Recognizer()
    recognizer.energy_threshold = 300
    recognizer.dynamic_energy_threshold = True

    try:
        with sr.Microphone() as source:
            logger.info("Push-to-Talk listening on microphone...")
            recognizer.adjust_for_ambient_noise(source, duration=0.4)
            try:
                audio = recognizer.listen(
                    source, timeout=timeout_seconds, phrase_time_limit=phrase_time_limit
                )
            except sr.WaitTimeoutError:
                return {"success": False, "transcript": "", "error": "No speech detected before timeout."}

            try:
                transcript = recognizer.recognize_google(audio, language=lang)
                logger.info(f"Push-to-Talk transcript: '{transcript}'")
                return {"success": True, "transcript": transcript.strip(), "error": None}
            except sr.UnknownValueError:
                return {"success": False, "transcript": "", "error": "Could not understand audio."}
            except Exception as exc:
                return {"success": False, "transcript": "", "error": f"Speech service error: {exc}"}
    except (OSError, AttributeError) as mic_err:
        logger.warning(f"Microphone device unavailable: {mic_err}")
        return {"success": False, "transcript": "", "error": f"Microphone unavailable: {mic_err}"}
    except Exception as exc:
        logger.error(f"STT error: {exc}")
        return {"success": False, "transcript": "", "error": str(exc)}


async def listen_for_codeword(codeword: str = "aslamlyekum", timeout_seconds: int = 5) -> bool:
    """Asynchronously listen for the codeword on the microphone."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _sync_listen, codeword, timeout_seconds)


async def listen_and_transcribe(
    timeout_seconds: int = 6,
    phrase_time_limit: int = 12,
    language: Optional[str] = None,
) -> Dict[str, Any]:
    """Asynchronously capture and transcribe a Push-to-Talk utterance."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _sync_transcribe, timeout_seconds, phrase_time_limit, language)


def speak(text: str, rate: Optional[int] = None, volume: Optional[float] = None) -> bool:
    """Speak text to the user via pyttsx3 TTS, respecting mute settings and cancellation."""
    global _active_engine, _is_speaking

    if not text:
        return False

    cfg = get_voice_config()
    if cfg.get("muted") or not cfg.get("tts_enabled", True):
        logger.debug("[TTS SKIPPED]: Voice output is muted or disabled.")
        return False

    logger.info(f"[TTS SPEAK]: {text}")

    if pyttsx3 is None:
        return False

    # Strip markdown symbols for cleaner spoken output
    clean_text = re.sub(r"```[\s\S]*?```", " Code block omitted. ", text)
    clean_text = re.sub(r"`([^`]+)`", r"\1", clean_text)
    clean_text = re.sub(r"[*_#>-]+", " ", clean_text).strip()
    if not clean_text:
        return False

    _stop_speech_event.clear()

    with _tts_lock:
        if _stop_speech_event.is_set():
            return False

        com_initialized = False
        try:
            import pythoncom
            pythoncom.CoInitialize()
            com_initialized = True
        except Exception:
            pass

        try:
            engine = pyttsx3.init()
            _active_engine = engine
            _is_speaking = True
            engine.setProperty("rate", rate if rate is not None else cfg.get("rate", 175))
            engine.setProperty("volume", volume if volume is not None else cfg.get("volume", 0.9))
            engine.say(clean_text)
            engine.runAndWait()
            return not _stop_speech_event.is_set()
        except Exception as exc:
            logger.warning(f"TTS engine error: {exc}")
            return False
        finally:
            _active_engine = None
            _is_speaking = False
            if com_initialized:
                try:
                    import pythoncom
                    pythoncom.CoUninitialize()
                except Exception:
                    pass
