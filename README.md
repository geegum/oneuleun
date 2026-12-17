# 오늘은!

식사 상황을 자연어로 이야기하거나 인원·예산·음식 종류를 고르면, 준비된 메뉴 목록에서 후보를 추천하고 비교하는 웹 프로토타입입니다. 현재 카탈로그는 대전 관평동의 57개 가게와 379개 메뉴를 대상으로 합니다.

## 구성

- **Flutter 웹:** 조건 선택, 대화, 추천 결과와 메뉴 비교, 모의 장바구니.
- **Python 서버:** 대화 및 추천 API, 카탈로그 필터, Qwen3-14B 4비트 모델.
- **GNN:** 일부 메뉴에 대한 Qwen 점수를 바탕으로 나머지 메뉴의 점수를 추정한 뒤, 유망 후보를 다시 Qwen으로 확인합니다. 체크포인트는 `data/gnn_v1/gnn_v2_completion.pt`에 포함돼 있습니다.
- **QLoRA 요청 해석기:** 요청 해석기의 학습·평가 코드와 데이터 초안을 포함합니다. 기본 서비스는 학습된 LoRA 해석기를 사용합니다.

```text
대화·조건 선택 → Qwen 요청 해석 → 메뉴 필터 → Qwen + GNN 채점 → 메뉴 비교
```

## 실행 환경

- Linux, Python 3.10, Flutter 3.50 / Dart 3.14 기준.
- NVIDIA GPU와 CUDA 사용 가능한 PyTorch가 필요합니다. 원래 실행 환경은 RTX 3090 24GB입니다. 다른 GPU의 최소 요구 메모리는 확인하지 않았습니다.
- 기본 모델은 약 11GB이며, 임베딩 모델과 설치 파일을 위한 추가 저장 공간 및 최초 다운로드 인터넷 연결이 필요합니다.

### 1. Python 환경 설치

프로젝트 루트에서 실행합니다. 다음은 CUDA 12.1용 PyTorch 설치 예시입니다. 드라이버와 환경에 맞는 PyTorch 빌드를 선택하세요.

```bash
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cu121
python -m pip install -r requirements.txt
```

### 2. 모델 준비

```bash
python scripts/download_models.py
```

이 명령은 [unsloth/Qwen3-14B-unsloth-bnb-4bit](https://huggingface.co/unsloth/Qwen3-14B-unsloth-bnb-4bit)과 [intfloat/multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small)을 `models/`에 내려받습니다. 기존 환경에서 사용한 리비전으로 고정돼 있으며, 모델 폴더는 Git에 포함되지 않습니다. 실행 전에 각 모델의 라이선스와 이용 조건을 확인하세요.

이미 모델이 있는 경우 재다운로드 대신 다음처럼 경로를 지정할 수 있습니다.

```bash
export QWEN_MODEL_PATH="/절대경로/qwen3-14b-nf4"
export E5_MODEL_PATH="/절대경로/multilingual-e5-small"
```

이 폴더를 기존 `food-llm` 폴더 안에 둔 현재 PC에서는 다음 경로를 사용할 수 있습니다. `.venv`와 모델 파일은 GitHub에 포함되지 않습니다.

```bash
export QWEN_MODEL_PATH="$(pwd)/../models/qwen3-14b-nf4"
export E5_MODEL_PATH="$(pwd)/../models/multilingual-e5-small"
```

`USE_GNN=0`으로 실행하면 E5 없이 Qwen이 후보를 모두 채점합니다. 이 경우 응답이 더 오래 걸릴 수 있습니다.

### 3. 웹 빌드 및 서버 실행

```bash
cd experiment_app
flutter pub get
flutter build web
cd ..
./run.sh
```

`ready on 127.0.0.1:18766`이 표시되면 브라우저에서 **http://127.0.0.1:18766**을 엽니다. 서버는 기본적으로 현재 컴퓨터에서만 접근할 수 있습니다. 포트를 바꾸려면 `PORT=18767 ./run.sh`처럼 실행하세요. 기존 서버와 동시에 모델을 올리면 GPU 메모리가 부족할 수 있습니다.

프론트엔드 파일을 수정한 뒤에는 다시 `flutter build web`을 실행해야 합니다. Python 서버 코드를 수정한 경우 서버도 재시작합니다.

## 폴더 안내

| 경로 | 내용 |
|---|---|
| `experiment_app/` | Flutter 웹 소스와 카탈로그 |
| `server_v5.py`, `conversation_v5.py` | 웹/API 서버와 대화 처리 |
| `qwen_judge_v5.py`, `judge_common.py`, `catalog.py` | 요청 해석·추천 및 카탈로그 읽기 |
| `gnn_helper.py`, `train_gnn*.py`, `data/gnn_v1/` | GNN 추론·학습 코드, 라벨, 체크포인트 |
| `train_planner_lora.py`, `eval_planner.py`, `data/planner_lora_v*/` | 요청 해석기 학습·평가 실험 |
| `experiment_log.py` | 참가자별 사용자 평가 기록 도구 |

## 데이터와 한계

서버와 웹은 같은 `experiment_app/assets/restaurants.json`을 사용합니다. 메뉴 순서는 GNN 및 음식 분류 ID와 연결돼 있으므로, 메뉴를 추가하거나 재정렬한다면 관련 모델·분류 데이터도 함께 검토해야 합니다.

공개 준비용 카탈로그에서는 리뷰 작성자 정보, 리뷰 원문, 리뷰에서 가져온 발췌문과 추적 메타데이터를 제외했습니다. 따라서 기존 화면의 **리뷰 목록과 메뉴별 리뷰 근거는 비어 있습니다.** 메뉴명·가게명·가격·설명과 추정 속성은 남아 있으므로 공개 전 원자료의 이용·재배포 조건도 확인하세요. 가격은 공개 검색 메뉴와 외부 집계 자료를 바탕으로 조사했으며, 거리에는 [© OpenStreetMap 기여자](https://www.openstreetmap.org/copyright)의 좌표 자료가 사용됐습니다. 원본 카탈로그에서 공개용 파일을 다시 만들 때는 `python scripts/make_public_catalog.py 원본.json 결과.json`을 사용할 수 있습니다.

기존에 보유한 원본 카탈로그와 리뷰 근거를 로컬에서 사용하려면 아래처럼 **별도 웹 빌드**를 만들 수 있습니다. 메뉴 ID와 순서가 공개 카탈로그와 일치해야 하며, 원본은 저장소에 복사되지 않습니다.

```bash
python scripts/build_local_web.py /절대경로/restaurants.json
export ONEULEUN_CATALOG="/절대경로/restaurants.json"
export ONEULEUN_EVIDENCE="/절대경로/web_evidence.json"
export ONEULEUN_WEB_DIR="$(pwd)/experiment_app/build/local-web"
./run.sh
```

이 로컬 빌드와 서버 응답에는 원본 리뷰가 포함됩니다. 다른 사람에게 서비스를 공개할 때도 해당 자료가 전달되므로 이용 권한과 공개 범위를 먼저 확인하세요. 빌드 결과는 Git에서 제외됩니다.

맛·영양·온도 등 일부 값은 실제 측정이 아닌 추정입니다. 가격과 배달 가능 여부는 실시간 정보가 아니며, 조리 시간·양·소화 등에 대한 모델 판단은 일반적 추정입니다. 재료나 알레르기 안전을 보장하지 않습니다. 모의 장바구니는 실제 주문·결제를 처리하지 않습니다.

## 로그와 사용자 평가

기본값에서는 서버 요청 로그를 저장하지 않습니다. `LOG_REQUESTS=1 ./run.sh`로 켜면 요청 문장과 추천 결과가 `data/public_v5_requests.jsonl`에 저장됩니다. 모델 판단 캐시 `data/judge_cache_v5.jsonl`에도 사용자가 입력한 표현이 들어갈 수 있습니다. 두 파일은 Git에서 제외됩니다.

실험 세션은 명시적으로 시작한 동안만 이벤트를 기록합니다. 한 번에 한 참가자만 사용해야 하며, 입력 원문 등을 기록하므로 사전 동의와 보관·삭제 정책이 필요합니다.

```bash
python experiment_log.py start p01
python experiment_log.py status
python experiment_log.py end
```

생성되는 `data/experiment_logs/` 역시 Git에서 제외됩니다. 원본 실험 로그, 녹음, 영상과 사용자 기록은 이 폴더에 포함하지 않았습니다.

## 검증 및 학습 실험

```bash
python -m unittest -v test_conversation_v5 test_server_conversation_v5 test_catalog
cd experiment_app
flutter test
flutter analyze
```

`train_planner_lora.py`는 `data/planner_lora_v2`를 사용해 QLoRA 어댑터를 학습합니다. `train_gnn_v2.py`는 포함된 개념 라벨을 사용합니다. 학습에는 별도의 GPU 시간과 메모리가 필요하며, 생성된 모델은 `models/`에서 Git으로 추적하지 않습니다. `data/planner_lora_v1`의 기존 실험은 해석 지표가 개선됐지만 최종 추천 품질의 개선은 확인되지 않았고, v2 데이터는 별도 검증이 필요합니다.

### 학습된 LoRA 어댑터 사용

`data/planner_lora_v1`로 학습한 요청 해석기 어댑터(3에폭, 약 257MB)는 용량 때문에 Git 대신 [Releases](https://github.com/geegum/oneuleun/releases/tag/planner-lora-v1)에 첨부돼 있습니다. 프로젝트 루트에서 실행하세요.

```bash
gh release download planner-lora-v1 -R geegum/oneuleun -p planner-lora-v1-epoch3.zip -D models
unzip models/planner-lora-v1-epoch3.zip -d models
```

압축을 풀면 `models/planner-lora-v1/epoch3`에 놓이고, 서버가 시작할 때 자동으로 불러와 기본 해석기로 사용합니다. 다른 위치의 어댑터를 쓰려면 `PLANNER_ADAPTER`로 경로를 지정하세요.

```bash
PLANNER_ADAPTER="/path/to/adapter" ./run.sh
```

어댑터가 없으면 서버 로그에 안내를 남기고 기본 프롬프트 해석기로 동작합니다. API 요청에서 `use_lora: false`를 보내면 요청마다 기본 해석기를 쓸 수 있습니다.

프로젝트 자체 코드의 라이선스는 아직 지정하지 않았습니다. 공개 배포 전에 팀이 선택한 라이선스를 별도로 추가하세요.

## GitHub에 올리기

새 Git 저장소를 만들고 업로드할 내용을 먼저 확인합니다. 모델, 빌드 파일, 요청·실험 로그는 `.gitignore`로 제외됩니다.

```bash
git init
git add .
git status
git commit -m "Add Oneuleun recommendation prototype"
```

이후 GitHub에서 빈 저장소를 만들고 해당 저장소의 안내에 따라 원격 저장소를 연결해 올리면 됩니다.
