"""Synthetic, sufficiently sized evidence for answer-path contract tests."""
from chat.rag import SourceChunk


def sufficient_sources(topic="VAWT", definition=None):
    definition = definition or f"{topic} is a wind turbine whose rotor turns around a vertical shaft."
    return [SourceChunk(
        f"source-{index}",
        definition + " " +
        f"During {topic} inspection step {index}, the operator records the reference value, the measured value, and the difference between these values. " +
        f"The {topic} inspection record {index} includes the instrument identity, the date of measurement, and the environmental conditions used during this particular check. " +
        f"In {topic} inspection check {index}, a stable reference helps the operator distinguish a persistent measurement error from an accidental fluctuation in the observed reading.",
        .9, "fixture-document", "fixture.pdf", index,
        heading_path=(topic,),
    ) for index in range(1, 13)]
