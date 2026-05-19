"""Main package for Cookiecutter."""

from importlib.metadata import version

from cookiecutter.main import cookiecutter
from cookiecutter.summary import GenerationResult, GenerationSummary

__version__ = version("cookiecutter")

__all__ = ['cookiecutter', 'GenerationSummary', 'GenerationResult']
