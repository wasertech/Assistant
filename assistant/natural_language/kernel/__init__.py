"""Assistant kernel — the stable model-facing protocol layer.

Sits above the provider-specific NL interface: directive objects and other
protocol primitives that must stay byte-stable regardless of which provider
speaks them (see :mod:`assistant.natural_language.kernel.directives`).

:mod:`assistant.natural_language.interface` remains the direct NL interface
with the model (providers); this package sits above it as the protocol layer.
"""
