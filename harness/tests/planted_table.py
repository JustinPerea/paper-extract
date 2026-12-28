#!/usr/bin/env python3
"""Planted-error comparisons are on hold.

An interrupted check or an unrelated failure can inflate the historical totals.
The raw counts remain in results/planted_counts.json and the earlier baseline
is preserved below. This command neither prints a comparison nor updates counts.
"""
import argparse


# (caught, planted) on the six tuned papers, 2026-12-22, by the code of commit a6d8a7d. Only these totals were kept.
BEFORE = {"delete word": (58, 60), "replace word": (60, 60), "insert not": (59, 60), "delete not": (60, 60), "opposite word": (60, 60), "change digit": (59, 60),
          "delete sentence": (60, 60), "appendix sentence": (0, 18), "swap cells": (12, 60), "equation, published only": (0, 50),
          "equation, agent file too": (50, 50), "figure note number": (10, 60), "overview decimal": (0, 60), "overview integer": (0, 60)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*")
    parser.add_argument("--latex", action="store_true")
    parser.add_argument("--save-counts", action="store_true")
    parser.parse_args()
    parser.exit(2, "Comparison tables are withheld while the scoring method is under review. No counts were saved.\n")


if __name__ == "__main__":
    main()
