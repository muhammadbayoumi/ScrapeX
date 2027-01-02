"""Tests for `scrapex.sites.caterpillar.spec_lines` (#2275).

Every label, model and figure in this file is invented. None is taken from a
real machine.
"""
from __future__ import annotations

import pytest

from scrapex.sites.caterpillar import SpecLine, spec_lines


def test_two_sections_with_two_labels_each_preserve_order_and_sections():
    lines = [
        "Drive Unit",
        "Rated Output",
        "90 hp",
        "67 kW",
        "Peak Torque",
        "320 lb-ft",
        "434 N·m",
        "Chassis",
        "Working Mass",
        "18,400 lb",
        "8,346 kg",
        "Overall Width",
        "92 in",
        "2,337 mm",
    ]
    assert spec_lines(lines) == (
        SpecLine("Drive Unit", "Rated Output", "90 hp", "67 kW"),
        SpecLine("Drive Unit", "Peak Torque", "320 lb-ft", "434 N·m"),
        SpecLine("Chassis", "Working Mass", "18,400 lb", "8,346 kg"),
        SpecLine("Chassis", "Overall Width", "92 in", "2,337 mm"),
    )


def test_label_with_identical_word_values_is_accepted():
    lines = [
        "Cab Options",
        "Backup Horn",
        "Standard",
        "Standard",
    ]
    assert spec_lines(lines) == (
        SpecLine("Cab Options", "Backup Horn", "Standard", "Standard"),
    )


def test_two_engine_sections_with_same_labels_stay_distinct():
    lines = [
        "Engine Option Alpha",
        "Output",
        "105 hp",
        "78 kW",
        "Displacement",
        "244 in³",
        "4.0 L",
        "Engine Option Beta",
        "Output",
        "120 hp",
        "89 kW",
        "Displacement",
        "268 in³",
        "4.4 L",
    ]
    assert spec_lines(lines) == (
        SpecLine("Engine Option Alpha", "Output", "105 hp", "78 kW"),
        SpecLine("Engine Option Alpha", "Displacement", "244 in³", "4.0 L"),
        SpecLine("Engine Option Beta", "Output", "120 hp", "89 kW"),
        SpecLine("Engine Option Beta", "Displacement", "268 in³", "4.4 L"),
    )


def test_duplicate_label_in_same_section_yields_two_records():
    lines = [
        "Hydraulics",
        "Circuit Pressure",
        "3,100 psi",
        "21,374 kPa",
        "Circuit Pressure",
        "3,600 psi",
        "24,821 kPa",
    ]
    assert spec_lines(lines) == (
        SpecLine("Hydraulics", "Circuit Pressure", "3,100 psi", "21,374 kPa"),
        SpecLine("Hydraulics", "Circuit Pressure", "3,600 psi", "24,821 kPa"),
    )


def test_label_starting_with_figure_and_unit_is_parsed_as_label():
    lines = [
        "Reach",
        "4.5 m Long Stick",
        "19.5 ft",
        "5.94 m",
    ]
    assert spec_lines(lines) == (
        SpecLine("Reach", "4.5 m Long Stick", "19.5 ft", "5.94 m"),
    )


def test_whitespace_line_breaks_nbsp_and_blank_lines_are_cleaned():
    nbsp = chr(0xA0)
    lines = [
        "",
        f"   {nbsp}  ",
        f"  Drive{nbsp}{nbsp}Unit \n",
        f"  Rated\t\nOutput{nbsp} ",
        f"  90{nbsp}hp  ",
        "  67   kW\r\n",
        "\t\n",
    ]
    assert spec_lines(lines) == (
        SpecLine("Drive Unit", "Rated Output", "90 hp", "67 kW"),
    )


@pytest.mark.parametrize("measure", [
    "1,234.5 kg",
    "0 lb",
    "-5 °C",
    "7 m³",
    "0.5-0.7 m³",
    "0.5 - 0.7 m³",
])
def test_supported_measure_shapes_are_accepted(measure):
    lines = [
        "Test Section",
        "Sample Spec",
        "10 units",
        measure,
    ]
    assert spec_lines(lines) == (
        SpecLine("Test Section", "Sample Spec", "10 units", measure),
    )


def test_two_sections_in_a_row_are_refused():
    lines = [
        "Section One",
        "Section Two",
        "Rated Output",
        "90 hp",
        "67 kW",
    ]
    with pytest.raises(ValueError) as exc:
        spec_lines(lines)
    msg = str(exc.value)
    assert "1" in msg
    assert "Section One" in msg
    assert "the page layout has changed" in msg


def test_label_with_single_value_at_end_is_refused():
    lines = [
        "Drive Unit",
        "Rated Output",
        "90 hp",
        "67 kW",
        "Trailing Label",
        "120 lb",
    ]
    with pytest.raises(ValueError) as exc:
        spec_lines(lines)
    msg = str(exc.value)
    assert "5" in msg
    assert "Trailing Label" in msg
    assert "the page layout has changed" in msg


def test_label_with_different_non_measure_words_is_refused():
    lines = [
        "Drive Unit",
        "Rated Output",
        "90 hp",
        "67 kW",
        "Fuel Type",
        "Diesel",
        "Electric",
    ]
    with pytest.raises(ValueError) as exc:
        spec_lines(lines)
    msg = str(exc.value)
    assert "5" in msg
    assert "Fuel Type" in msg
    assert "the page layout has changed" in msg


def test_label_before_any_section_is_refused():
    lines = [
        "Rated Output",
        "90 hp",
        "67 kW",
    ]
    with pytest.raises(ValueError) as exc:
        spec_lines(lines)
    msg = str(exc.value)
    assert "1" in msg
    assert "Rated Output" in msg
    assert "the page layout has changed" in msg


def test_empty_and_blank_only_inputs_return_empty_tuple():
    assert spec_lines([]) == ()
    assert spec_lines(["", "   ", "\t\n", chr(0xA0)]) == ()


def test_accepts_a_single_pass_iterable_and_rejects_non_measure_value_pair():
    lines = iter([
        "Reach",
        "Stick Length",
        "19.5 ft",
        "5.94 m",
    ])
    assert spec_lines(lines) == (
        SpecLine("Reach", "Stick Length", "19.5 ft", "5.94 m"),
    )

    with pytest.raises(ValueError, match="the page layout has changed"):
        spec_lines(["Reach", "Config", "4.5 m Long Stick", "5.94 m"])
