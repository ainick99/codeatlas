#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module docstring.

Spans several lines.
"""

VALUE = """not a docstring

still code"""  # trailing comment


def documented():
    '''Single-quoted docstring.'''
    # a comment line

    return VALUE  # code with a comment
