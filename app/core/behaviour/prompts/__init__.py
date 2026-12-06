"""Every instruction text that a model reads, one file for each reader.

A template has {names} in it. The code that sends the prompt fills them in
with .format(), and writes {{ and }} for a literal brace.
"""
