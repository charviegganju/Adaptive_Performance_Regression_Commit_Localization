"""Perfhound gateway, copied into this project.

Source: https://github.com/Kanika1779/PERFHOUND (src/perfhound), commit e2ed8c2, by Kanika Bhardwaj.
Only the gateway package (perfhound.gateway) is included: it reads every commit between `good` and
`bad` with files, diff, changed Java/Python functions and, with a GitHub token, pull requests.
The import path is unchanged (`from perfhound.gateway import Gateway`), so code written for
PERFHOUND works here as is. Please keep this note when updating the copy.
"""

__version__ = "0.0.1"
