# -*- coding: utf-8 -*-
"""Streamlit 진입점(app.py).

실제 앱은 같은 폴더의 ``youtube_audio_downloader.py`` 이며, 이 파일은 저장소 루트에
``app.py`` 하나만 지정해도 그대로 실행되도록 연결만 한다. (원본 파일은 그대로 유지)

- 원본 스크립트는 ``if __name__ == "__main__": main()`` 로 실행되므로
  ``run_name="__main__"`` 으로 실행하면 기존과 동일하게 동작한다.
- Streamlit 은 화면을 갱신할 때마다 이 파일을 다시 실행하기 때문에
  ``import`` 대신 ``runpy.run_path`` 로 원본 스크립트를 매번 새로 실행한다.
"""

import os
import runpy
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

runpy.run_path(os.path.join(BASE_DIR, "youtube_audio_downloader.py"), run_name="__main__")
