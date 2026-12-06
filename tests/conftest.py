"""테스트 공통 설정: 저장소 최상위 폴더를 import 경로에 넣습니다.

실행: 저장소 폴더에서  python -m pytest
- 인터넷·OpenAI API를 쓰지 않습니다 (요금 0원, 오프라인에서도 동작).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
