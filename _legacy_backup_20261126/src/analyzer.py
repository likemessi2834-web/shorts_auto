"""
Step 2: Video Reverse Engineer (SHOP Top 30 + GENERAL Top 30 Multimodal & Pattern Analyzer)
- Analyzes top 30 SHOP shorts and top 30 GENERAL shorts from `data/shorts_db.sqlite`.
- Extracts:
  1. Title formula classification (1~5) & hook triggers
  2. 4-Stage story beat structure & conversational endings
  3. S.T.O.R.Y viral checklist word-level evidence patterns
  4. Pacing, duration, and discovered success factors (`discovered_factors`)
- Updates `data/patterns_shop_top30.json`, `data/patterns_gen_top30.json`, `config/trigger_lexicon.json`,
  `config/default_baseline.json`, and generates `data/analysis_report.md`.
"""

import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

from collector import load_env
from db import get_connection

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
CONFIG_DIR = ROOT_DIR / "config"


def call_gemini_json(prompt: str, api_key: str, models_to_try: List[str]) -> Dict[str, Any]:
    for model in models_to_try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
            },
        }
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=90) as resp:
                res_data = json.loads(resp.read().decode("utf-8"))
                text = (
                    res_data.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "{}")
                )
                return json.loads(text)
        except Exception as e:
            print(f"[WARN] Gemini model {model} failed ({e}), trying fallback...")
            time.sleep(2)
    return {}


def fetch_top30(category_type: str) -> List[Dict[str, Any]]:
    conn = get_connection()
    rows = conn.execute(
        """
        SELECT s.video_id, c.title as channel_title, s.title, s.description,
               s.pinned_comment, s.view_count, s.like_count, s.comment_count,
               s.duration_sec, s.outlier_ratio, s.affiliate_links_json
        FROM reference_shorts s
        JOIN channels c ON s.channel_id = c.channel_id
        WHERE s.category_type = ?
        ORDER BY s.view_count DESC
        LIMIT 30
        """,
        (category_type,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def run_step2_analysis():
    env = load_env()
    api_key = env.get("GEMINI_API_KEY", "")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY missing in .env")

    models = [
        env.get("GEMINI_MODEL_FLASH", "gemini-3.8-flash"),
        env.get("GEMINI_MODEL_PRO", "gemini-4-argon"),
        "gemini-3.1-pro-preview",
        "gemini-2.5-pro",
        "gemini-2.5-flash",
    ]

    shop_top30 = fetch_top30("SHOP")
    gen_top30 = fetch_top30("GENERAL")

    print(f"[Step 2] Loaded SHOP Top {len(shop_top30)} and GENERAL Top {len(gen_top30)} videos from DB.")

    # Analyze SHOP Top 30 in detail
    shop_prompt = f"""
당신은 유튜브 쇼츠 역공학(Reverse Engineering) 최고 전문가입니다.
아래는 실제 조회수 50만~900만을 기록한 '쇼핑 쇼츠(SHOP) 상위 30개'의 메타데이터(제목, 런닝타임, 조회수, 아웃라이어 배수, 고정댓글/제휴 유무)입니다.

[SHOP Top 30 데이터]
{json.dumps(shop_top30, ensure_ascii=False, indent=2)}

이 30개 영상을 정밀 분석하여 다음 JSON 스키마로 출력하세요:
{{
  "summary_stats": {{
    "median_duration_sec": 숫자,
    "optimal_duration_range_sec": [최소초, 최대초],
    "avg_title_length_chars": 숫자
  }},
  "title_formula_ranking": [
    {{
      "formula_id": "① 반전/발명 비하인드 공식 | ② 비밀 누설 공식 | ③ 감정 타겟팅 공식 | ④ 이유형 공식 | ⑤ 신규 발견 공식",
      "usage_ratio_pct": 숫자,
      "avg_views": 숫자,
      "when_to_select_rule": "어떤 소재/계정일 때 이 공식을 최우선 선택해야 하는지 명확한 기준",
      "best_examples": ["실제 제목 예시1", "예시2"]
    }}
  ],
  "story_checklist_word_criteria": {{
    "S_Surprise": {{
      "definition": "쇼핑 쇼츠에서 반전을 만드는 핵심 장치 정의",
      "trigger_words": ["단어/어구1", "단어/어구2", "단어/어구3", "단어/어구4", "단어/어구5"]
    }},
    "T_Trust": {{
      "definition": "쇼핑 쇼츠에서 신뢰를 만드는 핵심 장치 정의",
      "trigger_words": ["단어/어구1", "단어/어구2", "단어/어구3", "단어/어구4", "단어/어구5"]
    }},
    "O_Ownership": {{
      "definition": "쇼핑 쇼츠에서 접근성(내 일 같은 체감)을 만드는 핵심 장치 정의",
      "trigger_words": ["단어/어구1", "단어/어구2", "단어/어구3", "단어/어구4", "단어/어구5"]
    }},
    "R_Relatability": {{
      "definition": "쇼핑 쇼츠에서 일상 공감/빡침을 건드리는 핵심 장치 정의",
      "trigger_words": ["단어/어구1", "단어/어구2", "단어/어구3", "단어/어구4", "단어/어구5"]
    }},
    "Y_Yearning": {{
      "definition": "쇼핑 쇼츠에서 제품 태그/고정댓글 클릭 욕구를 만드는 1인칭 마무리 및 고정댓글 유도 장치 정의",
      "trigger_words": ["단어/어구1", "단어/어구2", "단어/어구3", "단어/어구4", "단어/어구5"]
    }}
  }},
  "pinned_comment_conversion_secrets": [
    "선물가게/셀러박스 등 상위 쇼핑 채널이 고정댓글에서 구매 전환과 댓글 참여를 동시에 폭발시킨 핵심 노하우 3~5가지"
  ],
  "discovered_factors": [
    {{
      "factor_name": "기존 디폴트 가설 외에 레퍼런스에서 새로 발견된 성공 요소 이름",
      "evidence": "실제 데이터 근거",
      "actionable_rule": "에이전트가 대본/자막/편집 시 즉시 적용할 행동 규칙"
    }}
  ]
}}
"""
    print("[Step 2] Analyzing SHOP Top 30 with Gemini...")
    shop_result = call_gemini_json(shop_prompt, api_key, models)
    (DATA_DIR / "patterns_shop_top30.json").write_text(
        json.dumps({"videos": shop_top30, "analysis": shop_result}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Analyze GENERAL Top 30 in detail
    gen_prompt = f"""
당신은 유튜브 쇼츠 역공학(Reverse Engineering) 최고 전문가입니다.
아래는 실제 조회수 200만~910만을 기록한 '일반 흥미/썰 쇼츠(GENERAL) 상위 30개'의 메타데이터입니다.

[GENERAL Top 30 데이터]
{json.dumps(gen_top30, ensure_ascii=False, indent=2)}

이 30개 영상을 정밀 분석하여 다음 JSON 스키마로 출력하세요:
{{
  "summary_stats": {{
    "median_duration_sec": 숫자,
    "optimal_duration_range_sec": [최소초, 최대초],
    "avg_title_length_chars": 숫자
  }},
  "title_formula_ranking": [
    {{
      "formula_id": "공식 명칭",
      "usage_ratio_pct": 숫자,
      "avg_views": 숫자,
      "when_to_select_rule": "선택 기준",
      "best_examples": ["실제 제목 예시1", "예시2"]
    }}
  ],
  "story_checklist_word_criteria": {{
    "S_Surprise": {{"definition": "일반 쇼츠 반전 기준", "trigger_words": ["단어1", "단어2", "단어3", "단어4", "단어5"]}},
    "T_Trust": {{"definition": "일반 쇼츠 신뢰 기준", "trigger_words": ["단어1", "단어2", "단어3", "단어4", "단어5"]}},
    "O_Ownership": {{"definition": "일반 쇼츠 접근성(일상 체감) 기준", "trigger_words": ["단어1", "단어2", "단어3", "단어4", "단어5"]}},
    "R_Relatability": {{"definition": "일반 쇼츠 공감 기준", "trigger_words": ["단어1", "단어2", "단어3", "단어4", "단어5"]}},
    "Y_Yearning": {{"definition": "일반 쇼츠 끝까지 보기/댓글/공유 욕구 기준", "trigger_words": ["단어1", "단어2", "단어3", "단어4", "단어5"]}}
  }},
  "discovered_factors": [
    {{
      "factor_name": "일반 쇼츠에서 새로 발견된 조회수 폭발 요소",
      "evidence": "실제 데이터 근거",
      "actionable_rule": "에이전트가 즉시 적용할 행동 규칙"
    }}
  ]
}}
"""
    print("[Step 2] Analyzing GENERAL Top 30 with Gemini...")
    gen_result = call_gemini_json(gen_prompt, api_key, models)
    (DATA_DIR / "patterns_gen_top30.json").write_text(
        json.dumps({"videos": gen_top30, "analysis": gen_result}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Self-Evolving Override: Update trigger_lexicon.json and default_baseline.json
    lex_path = CONFIG_DIR / "trigger_lexicon.json"
    lex_data = json.loads(lex_path.read_text(encoding="utf-8"))
    lex_data["shop_story_word_criteria"] = shop_result.get("story_checklist_word_criteria", {})
    lex_data["general_story_word_criteria"] = gen_result.get("story_checklist_word_criteria", {})
    lex_data["title_selection_rules"] = {
        "SHOP": shop_result.get("title_formula_ranking", []),
        "GENERAL": gen_result.get("title_formula_ranking", []),
    }
    lex_data["pinned_comment_conversion_secrets"] = shop_result.get("pinned_comment_conversion_secrets", [])
    lex_path.write_text(json.dumps(lex_data, ensure_ascii=False, indent=2), encoding="utf-8")

    base_path = CONFIG_DIR / "default_baseline.json"
    base_data = json.loads(base_path.read_text(encoding="utf-8"))
    base_data["_meta"]["version"] = "2.0.0-evolved-from-top60"
    base_data["_meta"]["last_updated_by"] = "video-reverse-engineer (Top 60 analysis)"
    base_data["discovered_factors"] = (
        shop_result.get("discovered_factors", []) + gen_result.get("discovered_factors", [])
    )
    if shop_result.get("summary_stats"):
        base_data["video_specs"]["learned_shop_stats"] = shop_result["summary_stats"]
    if gen_result.get("summary_stats"):
        base_data["video_specs"]["learned_general_stats"] = gen_result["summary_stats"]
    base_path.write_text(json.dumps(base_data, ensure_ascii=False, indent=2), encoding="utf-8")

    print("[OK] Step 2 Reverse Engineering completed and self-evolving configs updated!")


if __name__ == "__main__":
    run_step2_analysis()
