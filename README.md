# Docs-as-code 프로젝트 템플릿

## README URL로 적용

적용할 Git 저장소를 에이전트에서 열고 다음 한 줄을 프롬프트에 붙여넣습니다.

```text
https://github.com/yiminan/docs-as-code-template/blob/main/README.md 의 템플릿을 현재 프로젝트에 적용해줘.
```

### 적용 절차

1. 프롬프트로 받은 README를 읽고, 해당 URL과 같은 저장소의 같은 브랜치, 태그 또는 커밋에서 아래 파일을 가져옵니다. 파일은 `git clone`이나 `curl -fsSL -o`로 바이트 그대로 받습니다. `git archive`는 받은 clone에서만 씁니다. 웹 페이지를 요약하는 도구는 이 README를 읽는 데만 씁니다. 생성된 `.svg`를 바이트 그대로 받을 수 없으면 `.d2`만 가져와 D2 v0.11.0으로 그 파일만 다시 만듭니다(`env -i PATH="$PATH" d2 docs/architecture/service-flow/service-flow.d2 docs/architecture/service-flow/service-flow.svg`). `env -i`는 `D2_*` 환경 변수가 결과를 바꾸지 않게 합니다. 둘 다 할 수 없는데 지도 폴더를 새로 추가해야 하면 적용을 멈추고 그 사실을 알려줍니다. SVG 없이 적용하면 문서 링크 검사와 그림 검사가 실패합니다.
   - [AGENTS.md](AGENTS.md)와 [CLAUDE.md](CLAUDE.md)
   - [문서 목차](docs/README.md)와 목차에 연결된 `docs/`의 개요 및 양식 파일
   - [할 일](docs/todo.md)
   - [서비스 흐름 지도](docs/architecture/service-flow/README.md)가 있는 `docs/architecture/service-flow/` 폴더 전체와 [그림 렌더링 스크립트](.github/scripts/render-diagrams.sh)
   - [PR 양식](.github/pull_request_template.md), [문서 링크 검사 워크플로](.github/workflows/docs-links.yml), [그림 검사 워크플로](.github/workflows/docs-diagrams.yml)
2. `git rev-parse --show-toplevel`로 적용 대상의 루트를 확인하고 기존 에이전트 지침, 문서, PR 양식, CI를 살핍니다. 파일을 복사하거나 지침을 병합하기 전에 [할 일 문서 확인](#할-일-문서-확인) 절차로 기록 위치를 정합니다. 대상에서 새로 필요한 파일은 템플릿의 상대 경로에 추가하고, 이미 쓰는 파일은 아래 **기존 프로젝트에 적용** 절차에 따라 병합합니다. 템플릿 저장소의 README와 Git 이력은 원본에 둡니다.
3. 같은 요청을 다시 실행해도 추가한 지침이나 링크가 중복되지 않게 합니다. 적용한 파일과 문서 링크를 확인한 뒤 변경한 경로, 실행한 검증 결과, 대상 프로젝트의 첫 작업 계획 위치를 알려줍니다. 변경은 대상의 작업 트리에 남깁니다.

## 새 프로젝트에 적용

위 적용 파일을 저장소 루트에 배치합니다. 저장소 루트에서 새 에이전트 세션을 시작하면 추가한 작업 지침으로 첫 작업을 진행할 수 있습니다.

## 기존 프로젝트에 적용

1. 기존 `AGENTS.md`에 공통 작업 규칙을 합칩니다. Codex에 `AGENTS.override.md`가 우선 적용되면 해당 파일에도 공통 규칙을 반영합니다. 루트 `CLAUDE.md`의 기존 지침을 보존하고 `@AGENTS.md` 가져오기를 한 번만 둡니다.
2. 기존 문서 목차에 [첫 작업 체크리스트와 기능 명세 안내](docs/README.md)를 합치고 필요한 양식을 가져옵니다. 기존 PR 양식에는 [템플릿의 문서 확인 항목](.github/pull_request_template.md)을 합칩니다. 같은 범위를 검사하는 문서 링크 CI가 있으면 재사용하고, 없으면 [링크 검사 워크플로](.github/workflows/docs-links.yml)를 추가하거나 기존 워크플로에 통합합니다. 서비스 흐름 지도와 그림 검사 워크플로는 [서비스 흐름 지도 확인](#서비스-흐름-지도-확인) 절차를 따릅니다.
3. 작업 지침, 문서 목차, README, PR 양식에 가져온 상대 링크를 각 문서의 위치를 기준으로 기존 저장소의 파일 경로와 제목 앵커에 맞춥니다.
4. 각 도구가 읽을 작업 지침 파일에 공통 규칙이 들어 있는지 확인하고, 통합한 문서의 링크를 검사합니다.

### 할 일 문서 확인

1. 기존 작업 지침과 문서 목차가 할 일 기록 위치로 지정한 Markdown 파일을 확인합니다. 서로 다른 목록을 지정하면 할 일 문서, 기록 규칙, 링크의 추가를 함께 보류합니다. 나머지 템플릿 적용은 진행하고, 어느 목록에 기록할지 사용자에게 확인합니다.
2. 기존에 지정한 목록이 있으면 그 파일을 사용합니다. 지정한 목록이 없으면 `docs/todo.md`, 루트 `TODO.md` 순서로 확인합니다. 둘 다 없으면 템플릿의 `docs/todo.md`를 복사합니다.
3. 기존 목록을 사용하면 내용과 기록 양식을 보존합니다. 문서 목차와 각 도구에서 실제 적용되는 작업 지침에 해당 파일의 상대 경로를 사용합니다. 이미 같은 파일을 가리키는 링크가 있으면 재사용하고, 할 일 기록 규칙은 각 지침 파일에 한 번만 둡니다.

### 서비스 흐름 지도 확인

1. 대상에 `docs/architecture/service-flow/`가 이미 있으면 그 안의 파일을 바꾸지 않습니다. 작업 지침, 문서 목차, 아키텍처 개요의 계기 문장과 링크만 그 지도에 맞춥니다. 작업 지침의 계기 문장에 적힌 D2 버전과 다시 만드는 방법도 그 지도의 것으로 바꾸고, 기준 버전을 알 수 없으면 `확인 필요`로 적습니다.
2. 다른 그림 도구나 같은 범위의 그림 검사 CI가 이미 있으면 그것을 재사용하고, 작업 지침의 계기 문장이 그 그림의 원본 경로를 가리키게 합니다. 이때 `docs/architecture/service-flow/`, 렌더링 스크립트, 그림 검사 워크플로는 가져오지 않습니다.
3. 그림 검사 워크플로와 렌더링 스크립트를 추가하기 전에 사용자 작업 트리가 아닌 HEAD의 임시 worktree에서 렌더링 스크립트를 실행해 결과를 확인합니다. 사용자 작업 트리에서 그림을 다시 만들거나 `git restore`로 되돌리지 않습니다. 먼저 `git rev-parse -q --verify HEAD`로 커밋이 있는지 확인하고, 커밋이 있을 때만 아래를 실행합니다.

   ```sh
   base="$(mktemp -d)"; tmp="${base}/wt"
   git worktree add --detach "${tmp}" HEAD
   mkdir -p "${tmp}/.github/scripts"
   cp <가져온 render-diagrams.sh> "${tmp}/.github/scripts/"
   bash "${tmp}/.github/scripts/render-diagrams.sh"; echo "exit=$?"
   git -C "${tmp}" -c core.quotePath=false status --porcelain -- docs
   git -C "${tmp}" -c core.quotePath=false ls-files -- 'docs/*.d2' ':(exclude,glob)docs/**/_*.d2'
   git worktree remove --force "${tmp}"; rmdir "${base}"
   ```

   마지막 `ls-files`는 HEAD에 있는 원본 `.d2`를 보여 줍니다. 중간에 끊기면 `git worktree list`로 남은 임시 worktree를 찾아 `git worktree remove --force`로 지웁니다. 확인 결과에 따라 다음처럼 처리합니다.

   | 결과 | 처리 |
   | --- | --- |
   | 커밋이 없어 HEAD가 없음 | 확인을 생략하고 워크플로와 스크립트를 추가합니다. 그림 확인은 `미실행`으로 알려줍니다. |
   | 종료 코드 2(D2가 없거나 버전이 다름)이고 HEAD에 원본 `.d2`가 없음 | 워크플로와 스크립트를 추가합니다. 그림 확인은 `미실행`으로 알려줍니다. |
   | 종료 코드 2이고 HEAD에 원본 `.d2`가 있음 | 기존 원본을 D2 v0.11.0으로 확인하지 못했습니다. 워크플로와 스크립트를 추가하지 않고, 원본 경로와 그림 확인 `미실행`을 알려줍니다. |
   | 종료 코드 0이고 `status` 출력이 없음 | 워크플로와 스크립트를 추가합니다. |
   | 종료 코드 0이지만 `status`에 변경이 있음 | 기존 원본과 SVG가 맞지 않거나 D2 버전이 다릅니다. 워크플로와 스크립트를 추가하지 않고 바뀐 경로를 알려줍니다. |
   | 그 밖의 실패 | 워크플로와 스크립트를 추가하지 않고 실패 내용을 알려줍니다. |

   스크립트는 `docs/` 아래의 모든 원본을 다시 그립니다. 그래서 워크플로를 추가하지 않을 때는 스크립트도 가져오지 않습니다. 기준 버전을 정하기 전에 기존 그림이 바뀌지 않게 하려는 것입니다. 이때 대상에 `docs/architecture/service-flow/`가 없으면 그 폴더도 가져오지 않고, 2번처럼 계기 문장이 기존 원본을 가리키게 합니다. 가리킬 원본이 없으면 계기 문장을 넣지 않고 `확인 필요`로 알려줍니다. 가져온 지도 문서가 없는 스크립트와 워크플로를 가리키지 않게 하려는 것입니다.

## 첫 작업 계획

[문서 목차의 첫 작업 체크리스트](docs/README.md#첫-작업-계획)로 프로젝트 개요와 첫 기능 명세를 준비합니다.

PR 리뷰에서는 연결한 문서가 변경 내용과 일치하는지 확인합니다. GitHub Actions는 저장소 루트와 `docs/`의 Markdown 파일에서 내부 링크와 앵커를 검사하고, D2 원본과 SVG의 일치도 검사합니다.
