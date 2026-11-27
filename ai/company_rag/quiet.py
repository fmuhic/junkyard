"""Hides library messages that would bury the experiment's own progress lines."""

from huggingface_hub.utils import logging as hub_logging
from transformers.utils import logging as transformers_logging


def quiet_model_loading() -> None:
    """Hides two messages that appear every time a model loads. Errors are still shown.

    In offline mode, huggingface_hub warns that it "Could not reach the Hub" and then uses the
    cached copy, which is exactly what offline mode asked for. transformers also draws a
    "Loading weights" progress bar for every model, which says nothing useful here.
    """
    hub_logging.set_verbosity_error()
    transformers_logging.set_verbosity_error()
    transformers_logging.disable_progress_bar()
