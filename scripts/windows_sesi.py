"""Yalnızca denemeler için: Windows'un Türkçe sesiyle konuşma kaydı üretir. Dexstant kendisi konuşmaz."""
import asyncio
import io
import wave

import numpy as np


class Voice:
    def __init__(self, language="tr"):
        from winrt.windows.media.speechsynthesis import SpeechSynthesizer
        self.synth = SpeechSynthesizer()
        voice = next((v for v in SpeechSynthesizer.all_voices if v.language.lower().startswith(language)), None)
        self.available = voice is not None
        if voice:
            self.synth.voice = voice

    async def _render(self, text):
        from winrt.windows.storage.streams import DataReader
        stream = await self.synth.synthesize_text_to_stream_async(text)
        reader = DataReader(stream.get_input_stream_at(0))
        await reader.load_async(stream.size)
        buf = bytearray(stream.size)
        reader.read_bytes(buf)
        return bytes(buf)

    def render(self, text: str) -> tuple[np.ndarray, int]:
        with wave.open(io.BytesIO(asyncio.run(self._render(text)))) as w:
            pcm = np.frombuffer(w.readframes(w.getnframes()), np.int16).reshape(-1, w.getnchannels())[:, 0]
            return pcm.astype(np.float32) / 32768, w.getframerate()
