#!/usr/bin/env python3
"""Create an admin password hash without putting the password in the command line.

Type the password at the prompt. The shell history stores this command, not
the password. Paste the printed hash into backend/.env yourself. Do not commit
that file.
"""

from __future__ import annotations

import getpass
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.admin.sessions import hash_password


def main() -> int:
    password = getpass.getpass("관리자 비밀번호: ")
    confirm = getpass.getpass("다시 입력: ")
    if not password or password != confirm:
        print("비밀번호가 비어 있거나 일치하지 않습니다.", file=sys.stderr)
        return 2
    print(f"ADMIN_PASSWORD_HASH={hash_password(password)}")
    print("이 한 줄을 backend/.env 에 직접 넣으십시오. 저장소에는 추가하지 마십시오.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
