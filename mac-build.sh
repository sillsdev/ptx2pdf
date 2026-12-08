python3 -m venv --system-site-packages .venv
source .venv/bin/activate
pip3 install -e .[gui]
pip3 install pyinstaller uharfbuzz
pyinstaller ptxprint.spec -y

