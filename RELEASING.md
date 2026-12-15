# 릴리스 절차

템플릿 저장소에서 새 버전을 낼 때 따르는 절차입니다. 이 문서와 `scripts/`는 적용하는 프로젝트로 복사하지 않습니다.

1. 변경을 병합하기 전에 `python3 -B -m unittest discover -s scripts`로 업데이트 스크립트 테스트를 실행합니다. `-B`는 `scripts/__pycache__`가 생기지 않게 합니다.
2. 새 버전 번호를 정하고, [README](README.md)의 적용 프롬프트와 업데이트 프롬프트에 있는 태그를 새 버전으로 바꿔 같은 PR에 담습니다.
3. 병합한 `main` 커밋에 annotated tag를 만듭니다. 태그 이름은 `vX.Y.Z`, 메시지는 `vX.Y.Z: <요약>`으로 씁니다.
4. 태그마다 GitHub Release를 만듭니다. Watch의 Releases 알림은 Release를 게시할 때만 가고 태그만 푸시하면 가지 않습니다. 노트에는 "적용 파일 변경" 절을 두고 아래 명령의 결과를 적습니다. 출력이 없으면 "없음(이미 적용한 프로젝트는 업데이트하지 않아도 됩니다)"이라고 적습니다.

   ```sh
   git diff --stat <이전 태그> <새 태그> -- AGENTS.md CLAUDE.md docs .github .claude/skills/docs-template-update
   ```

5. 적용 범위는 `AGENTS.md`, `CLAUDE.md`, `docs/`, `.github/`, `.claude/skills/docs-template-update/`입니다. 범위를 바꾸면 README의 적용 파일 목록과 `scripts/template-update.py`의 `SCOPE`를 함께 고칩니다. 적용하는 프로젝트로 복사하지 않을 파일은 이 범위 밖에 둡니다.
