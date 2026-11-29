
import os, site, sys

# First, drop system-sites related paths.
original_sys_path = sys.path[:]
known_paths = set()
for path in {'c:\\users\\administrator\\pycharmprojects\\aitxt\\.venv\\lib\\site-packages', 'c:\\users\\administrator\\pycharmprojects\\aitxt\\.venv'}:
    site.addsitedir(path, known_paths=known_paths)
system_paths = set(
    os.path.normcase(path)
    for path in sys.path[len(original_sys_path):]
)
original_sys_path = [
    path for path in original_sys_path
    if os.path.normcase(path) not in system_paths
]
sys.path = original_sys_path

# Second, add lib directories.
# ensuring .pth file are processed.
for path in ['C:\\Users\\Administrator\\PycharmProjects\\AITXT\\pip-build-env-_09fn93l\\overlay\\Lib\\site-packages', 'C:\\Users\\Administrator\\PycharmProjects\\AITXT\\pip-build-env-_09fn93l\\normal\\Lib\\site-packages']:
    assert not path in sys.path
    site.addsitedir(path)
