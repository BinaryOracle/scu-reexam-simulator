"""Speech recognition providers have been removed from interview workflows."""

def test_ai_provider_has_no_transcription_or_synthesis_entrypoints():
    from app.services import ai

    assert not hasattr(ai, "transcribe")
    assert not hasattr(ai, "synthesize")
    assert not hasattr(ai, "media_audio")
