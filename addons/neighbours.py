"""Other programs here that put models on the same card."""


def setup(kite):
    kite.neighbour("ai-studio-model.service", "Local AI Studio", ["~/.local/bin/ai-studio", "unload"])
    kite.neighbour("local-ai-studio-model.service", "The old Local AI Studio")
    kite.neighbour("ollama.service", "Ollama")
