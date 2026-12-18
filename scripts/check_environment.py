"""File-based build preflight: compatible with legacy PowerShell argument passing."""
import argparse
import struct
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'vendor')]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('check',choices=('python','qt','version'))
    args=parser.parse_args()
    if args.check=='version':
        from nee_client import VERSION
        print(VERSION);return 0
    if sys.version_info[:2]!=(3,12) or struct.calcsize('P')!=8:
        print('Python 3.12 64-bit required; running: '+sys.version.split()[0],file=sys.stderr)
        return 1
    if args.check=='python':
        print('Python 3.12 64-bit: OK')
    else:
        try:
            from PySide6.QtWidgets import QApplication,QWidget
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
        except ImportError:
            print('Native Qt Widgets unavailable. Install requirements-build.txt with this virtual environment.',file=sys.stderr)
            return 1
        print('Native Qt Widgets: OK')
    return 0


if __name__=='__main__':raise SystemExit(main())
