# main.py
# A2UI v2 - 基于新 Catalog 的后端服务

import uvicorn
import json
import asyncio
import re
import httpx
import os
from datetime import datetime
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel
from typing import Optional, Dict, Any, List, AsyncGenerator
from stream_parser import StreamA2UIParser
from jsonschema import Draft7Validator
from schema import A2UI_SCHEMA as RUNTIME_A2UI_SCHEMA

app = FastAPI(title="A2UI Gift Assistant", version="2.0")

# ================= 配置 =================
from config import (
    LLM_API_URL as API_URL,
    LLM_API_TOKEN as TOKEN,
    LLM_MODEL_NAME as MODEL_NAME,
    LLM_STREAM as ENABLE_STREAM,
    A2UI_DELIMITER,
    print_config,
    get_model_info
)

# 日志目录
LOG_DIR = os.path.join(os.path.dirname(__file__), "logs")
os.makedirs(LOG_DIR, exist_ok=True)

# A2UI 运行时强校验开关
ENABLE_SCHEMA_VALIDATION = os.getenv("A2UI_STRICT_SCHEMA", "true").lower() == "true"
ENABLE_SCHEMA_AUTO_RETRY = os.getenv("A2UI_SCHEMA_AUTO_RETRY", "true").lower() == "true"
MAX_SCHEMA_RETRY = int(os.getenv("A2UI_SCHEMA_MAX_RETRY", "1"))

# 预编译 Schema 校验器（避免每次请求重复解析）
_A2UI_VALIDATOR = Draft7Validator(json.loads(RUNTIME_A2UI_SCHEMA))

# ================= 日志函数 =================
def save_llm_response(user_input: str, raw_response: str, parsed_data: Dict, request_type: str = "chat"):
    """
    保存 LLM 响应到日志文件
    
    Args:
        user_input: 用户输入
        raw_response: LLM 原始响应
        parsed_data: 解析后的数据
        request_type: 请求类型 (chat/action)
    """
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_filename = f"{timestamp}_{request_type}.json"
    log_path = os.path.join(LOG_DIR, log_filename)
    
    log_data = {
        "timestamp": datetime.now().isoformat(),
        "request_type": request_type,
        "user_input": user_input,
        "raw_response": raw_response,
        "parsed": {
            "text": parsed_data.get("text", ""),
            "a2ui": parsed_data.get("a2ui", [])
        }
    }
    
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(log_data, f, ensure_ascii=False, indent=2)
    
    print(f"📁 日志已保存: {log_filename}")
    return log_path

def print_a2ui_json(parsed_data: Dict):
    """打印完整的 A2UI JSON"""
    print("\n" + "="*60)
    print("📋 A2UI JSON 完整输出:")
    print("="*60)
    if parsed_data.get("text"):
        print(f"💬 文本: {parsed_data['text']}")
        print("-"*60)
    print("🎨 A2UI 组件:")
    print(json.dumps(parsed_data.get("a2ui", []), ensure_ascii=False, indent=2))
    print("="*60 + "\n")


def _format_validation_error(error) -> str:
    """格式化 schema 校验错误，输出可定位路径。"""
    path = "$"
    if error.absolute_path:
        path += "".join([f"[{repr(p)}]" for p in error.absolute_path])
    return f"{path}: {error.message}"


def validate_a2ui_payload(a2ui_payload: Any) -> Optional[str]:
    """
    校验 A2UI payload 是否符合 schema。
    返回 None 表示通过；返回字符串表示首个错误详情。
    """
    if not ENABLE_SCHEMA_VALIDATION:
        return None

    errors = sorted(_A2UI_VALIDATOR.iter_errors(a2ui_payload), key=lambda e: list(e.absolute_path))
    if not errors:
        return None
    return _format_validation_error(errors[0])

# ================= 加载提示词 =================
try:
    from prompt_builder import build_system_prompt, build_action_prompt
    SYSTEM_PROMPT = build_system_prompt(include_examples=True)
    print("✅ 已加载模块化提示词")
except ImportError as e:
    print(f"⚠️ prompt_builder 加载失败: {e}")
    SYSTEM_PROMPT = "你是一个 AI 送礼助手，帮助用户选择礼物。"

# ================= 请求模型 =================
class ChatRequest(BaseModel):
    user_input: str
    context_data: Optional[Dict[str, Any]] = {}

# ================= 工具函数 =================
def parse_action_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    仅解析 A2UI v0.9 action 载荷格式:
    {
      "version": "v0.9",
      "action": {
        "name": "...",
        "surfaceId": "...",
        "sourceComponentId": "...",
        "timestamp": "...",
        "context": {...}
      }
    }
    """
    if payload.get("version") != "v0.9":
        raise ValueError("Only A2UI v0.9 action payload is supported")

    action = payload.get("action")
    if not isinstance(action, dict):
        raise ValueError("Missing action object in payload")

    action_name = action.get("name") or ""
    context = action.get("context") or {}
    surface_id = action.get("surfaceId")
    source_component_id = action.get("sourceComponentId")

    if not action_name:
        raise ValueError("Missing action.name in payload")
    if not isinstance(context, dict):
        raise ValueError("Action context must be an object")

    return {
        "version": "v0.9",
        "action_name": action_name,
        "context": context,
        "surface_id": surface_id,
        "source_component_id": source_component_id
    }


def extract_a2ui_response(text: str) -> Dict:
    """
    从 LLM 响应中提取文本和 A2UI JSON
    格式：文本内容---a2ui_JSON---[...]
    """
    text = text.strip()
    
    if A2UI_DELIMITER in text:
        parts = text.split(A2UI_DELIMITER, 1)
        text_content = parts[0].strip()
        json_part = parts[1].strip() if len(parts) > 1 else "[]"
    else:
        text_content = ""
        json_part = text
    
    # 清理 markdown 代码块
    json_part = re.sub(r'^```(?:json)?\s*', '', json_part)
    json_part = re.sub(r'\s*```$', '', json_part)
    
    # 解析 JSON
    try:
        a2ui_json = json.loads(json_part)
    except json.JSONDecodeError:
        # 尝试提取 JSON 数组
        start = json_part.find('[')
        end = json_part.rfind(']')
        if start != -1 and end != -1 and end > start:
            try:
                a2ui_json = json.loads(json_part[start:end+1])
            except json.JSONDecodeError as e:
                print(f"❌ JSON 解析失败: {e}")
                print(f"   尝试解析: {json_part[start:start+200]}...")
                a2ui_json = []
        else:
            a2ui_json = []
    
    return {
        "text": text_content,
        "a2ui": a2ui_json
    }

# ================= LLM 调用 =================
def is_gemini_model(model_name: str) -> bool:
    """判断是否是 Gemini 模型"""
    return "gemini" in model_name.lower()

def get_api_url(base_url: str, model_name: str) -> str:
    """根据模型类型返回正确的 API URL"""
    if is_gemini_model(model_name):
        # Gemini 使用 /v1/responses
        return base_url if base_url.endswith("/responses") else base_url.replace("/chat/completions", "/responses")
    else:
        # OpenAI 兼容格式使用 /v1/chat/completions
        if "/responses" in base_url:
            return base_url.replace("/responses", "/chat/completions")
        elif "/chat/completions" in base_url:
            return base_url
        else:
            # 如果都不包含，添加 /chat/completions
            return base_url.rstrip("/") + "/chat/completions"

def build_payload(model_name: str, user_message: str) -> dict:
    """根据模型类型构建请求 payload"""
    if is_gemini_model(model_name):
        # Gemini 格式
        payload = {
            "model": model_name,
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": user_message}]
                }
            ],
            "generationConfig": {
                "temperature": 0.7
            }
        }
        
        # 使用配置决定是否开启流式
        if ENABLE_STREAM:
            payload["stream"] = True
            # print(f"🌊 已为 {model_name} 开启流式参数 (stream=True)")
            
        return payload
    else:
        # OpenAI 兼容格式 (DeepSeek, Qwen, Kimi, GLM 等)
        # 根据 JDCloud DeepSeek 文档调整
        payload = {
            "model": model_name,
            "messages": [
                {
                    "role": "user",
                    "content": user_message
                }
            ],
            "stream": ENABLE_STREAM  # 必填参数
        }
        
        # 可选参数：如果是 DeepSeek R1 等推理模型，可能需要 thinking_budget
        if "deepseek-r1" in model_name.lower():
             payload["thinking_budget"] = 1024
             
        # 默认添加一些通用参数
        # payload["max_tokens"] = 4096
        
        return payload

async def call_llm_service(
    user_input: str,
    context_data: Dict,
    request_type: str = "chat",
    schema_retry_count: int = 0,
    schema_feedback: str = ""
) -> Dict:
    """调用 LLM 服务"""
    
    user_message = f"{SYSTEM_PROMPT}\n\n---\n\nUser Input: {user_input}\nContext Data: {json.dumps(context_data, ensure_ascii=False)}"
    if schema_feedback:
        user_message += (
            "\n\n---\n\n"
            "上一次输出的 A2UI JSON 未通过 schema 校验，请严格修复后重试。\n"
            f"校验错误: {schema_feedback}\n"
            "要求：仅输出符合 schema 的 A2UI JSON。"
        )
    
    # 根据模型类型获取正确的 API URL
    actual_api_url = get_api_url(API_URL, MODEL_NAME)
    payload = build_payload(MODEL_NAME, user_message)
    
    print(f"📋 使用 {'Gemini' if is_gemini_model(MODEL_NAME) else 'OpenAI'} 格式请求")
    print(f"🔍 基础 API URL: {API_URL}")
    print(f"🔍 实际 API URL: {actual_api_url}")
    print(f"🔍 Model Name: {MODEL_NAME}")
    print(f"🔍 Payload (前500字符): {json.dumps(payload, ensure_ascii=False)[:500]}...")
    print(f"🔍 Payload keys: {list(payload.keys())}")

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {TOKEN}"
    }
    print(f"🔍 Headers (隐藏token): {{'Content-Type': 'application/json', 'Authorization': 'Bearer {TOKEN[:20]}...'}}")

    result = {
        "error_log": "",
        "success": False,
        "data": {"text": "", "a2ui": []}
    }

    max_retries = 3
    
    async with httpx.AsyncClient(verify=False, timeout=120.0) as client:
        for attempt in range(max_retries + 1):
            try:
                print(f"\n{'='*60}")
                print(f"📡 发送请求到 LLM (尝试 {attempt+1}/{max_retries+1})")
                print(f"{'='*60}")
                print(f"URL: {actual_api_url}")
                print(f"Model: {MODEL_NAME}")
                
                # 使用 stream 模式请求，以支持流式响应
                async with client.stream("POST", actual_api_url, json=payload, headers=headers) as resp:
                    print(f"✅ 响应状态: {resp.status_code}")
                    print(f"✅ 响应头 Content-Type: {resp.headers.get('content-type')}")
                    
                    if resp.status_code == 200:
                        response_text = ""
                        is_sse = "text/event-stream" in resp.headers.get("content-type", "")
                        
                        if is_sse:
                            print("🌊 检测到 SSE 流式响应，开始逐行读取...")
                            async for line in resp.aiter_lines():
                                if not line.strip(): continue
                                
                                data_str = ""
                                if line.startswith("data: "):
                                    data_str = line[6:]
                                elif line.strip().startswith("{"):
                                    # 兼容非标准 SSE，直接发送 JSON 的情况
                                    data_str = line
                                
                                if not data_str:
                                    continue
                                    
                                if data_str.strip() == "[DONE]":
                                    break
                                    
                                try:
                                    chunk_json = json.loads(data_str)
                                    # 尝试提取内容
                                    chunk_text = ""
                                    if "candidates" in chunk_json: # Gemini 格式
                                        candidates = chunk_json.get("candidates", [])
                                        if candidates and len(candidates) > 0:
                                            content = candidates[0].get("content", {})
                                            if content:
                                                parts = content.get("parts", [])
                                                chunk_text = "".join([p.get("text", "") for p in parts])
                                    elif "choices" in chunk_json: # OpenAI 兼容
                                        choices = chunk_json.get("choices", [])
                                        if choices and len(choices) > 0:
                                            delta = choices[0].get("delta", {})
                                            chunk_text = delta.get("content", "")
                                        else:
                                            # 有些结束包可能 choices 为空或不同结构，忽略即可
                                            pass
                                    
                                    if chunk_text:
                                        print(f"  - Chunk: {chunk_text[:50].replace(chr(10), ' ')}...")
                                        response_text += chunk_text
                                except Exception as e:
                                    print(f"⚠️ Chunk 解析失败: {e} | Data: {data_str[:50]}...")
                                    pass
                        else:
                            # 非流式，普通读取
                            print("📦 普通响应模式 (非 SSE)，正在读取完整内容...")
                            # 即使不是 SSE，如果对方分块传输，aiter_text 也能看到过程
                            async for chunk in resp.aiter_text():
                                if chunk:
                                    # 尝试判断是否是流式 JSON 数组的一部分 (Gemini REST 有时返回数组流)
                                    print(f"  - Body Part ({len(chunk)} chars): {chunk[:50].replace(chr(10), ' ')}...")
                                    response_text += chunk

                        if not response_text or not response_text.strip():
                            result['error_log'] = f"AI 响应为空"
                            return result

                        print(f"📝 LLM 完整响应长度: {len(response_text)} 字符")

                        # 如果是普通 JSON 响应，需要解析出 text 字段
                        if not is_sse:
                             try:
                                # 尝试解析整个响应为 JSON
                                api_result = json.loads(response_text)
                                # 提取文本逻辑复用
                                if "choices" in api_result:
                                    choices = api_result["choices"]
                                    if choices and len(choices) > 0:
                                        response_text = choices[0]["message"].get("content", "")
                                elif "candidates" in api_result:
                                    candidates = api_result["candidates"]
                                    if candidates and len(candidates) > 0:
                                        parts = candidates[0]["content"].get("parts", [])
                                        response_text = "".join([p.get("text", "") for p in parts])
                                # 如果是 Gemini 数组流 (即使没识别出 SSE)
                                elif isinstance(api_result, list): 
                                     extracted_text = ""
                                     for item in api_result:
                                         if "candidates" in item:
                                             parts = item["candidates"][0]["content"].get("parts", [])
                                             extracted_text += "".join([p.get("text", "") for p in parts])
                                     if extracted_text:
                                         response_text = extracted_text
                             except json.JSONDecodeError:
                                 # 也许已经是纯文本或者混合格式，保持 response_text 原样
                                 pass

                        # 解析 A2UI
                        try:
                            parsed = extract_a2ui_response(response_text)
                            print(f"✅ 解析成功! 文本: {len(parsed['text'])} 字符, A2UI 消息: {len(parsed['a2ui'])} 个")

                            # 运行时强校验
                            validation_error = validate_a2ui_payload(parsed.get("a2ui"))
                            if validation_error:
                                print(f"❌ A2UI Schema 校验失败: {validation_error}")
                                if ENABLE_SCHEMA_AUTO_RETRY and schema_retry_count < MAX_SCHEMA_RETRY:
                                    print(f"🔁 启动 schema 自动重试 ({schema_retry_count + 1}/{MAX_SCHEMA_RETRY})")
                                    return await call_llm_service(
                                        user_input=user_input,
                                        context_data=context_data,
                                        request_type=request_type,
                                        schema_retry_count=schema_retry_count + 1,
                                        schema_feedback=validation_error
                                    )
                                result['error_log'] = f"A2UI Schema 校验失败: {validation_error}"
                                return result

                            result['success'] = True
                            result['data'] = parsed
                            print_a2ui_json(parsed)
                            save_llm_response(user_input, response_text, parsed, request_type)
                            return result
                            
                        except Exception as e:
                            import traceback
                            traceback.print_exc()
                            result['error_log'] = f"A2UI 解析错误: {str(e)}"
                            return result
                    
                    elif resp.status_code == 429:
                        if attempt < max_retries:
                            wait_time = (2 ** attempt) + 1.0 
                            print(f"⚠️ 限流 (429)，等待 {wait_time}s 后重试...")
                            await asyncio.sleep(wait_time)
                            continue
                        else:
                            result['error_log'] = "API 限流，重试次数已用尽"
                            return result
                    else:
                        # 错误处理
                        error_body = await resp.aread()
                        error_text = error_body.decode('utf-8')[:1000]
                        print(f"\n{'='*60}")
                        print(f"❌ HTTP 错误 {resp.status_code}")
                        print(f"错误响应: {error_text}")
                        print(f"{'='*60}\n")
                        result['error_log'] = f"HTTP 错误: {resp.status_code} - {error_text}"
                        return result

            except Exception as e:
                import traceback
                traceback.print_exc()
                result['error_log'] = f"请求异常: {str(e)}"
                return result
    
    return result


# ================= 流式 LLM 调用（集成 StreamA2UIParser）=================
async def call_llm_stream_service(
    user_input: str,
    context_data: Dict,
    request_type: str = "chat",
) -> AsyncGenerator[str, None]:
    """
    流式调用 LLM，使用 StreamA2UIParser 实时解析并向前端推送 SSE 事件。

    SSE 事件类型：
      event: text      data: {"content": "..."}      — 分隔符前的文本片段
      event: a2ui_msg  data: {单条 A2UI 消息对象}     — 每个完整对象立即推送
                       (beginRendering / dataModelUpdate / surfaceUpdate 单组件)
      event: a2ui_done data: {"count": N}             — 全部消息推送完毕
      event: error     data: {"message": "..."}       — 错误详情
      event: done      data: {}                       — 流结束标志
    """
    user_message = (
        f"{SYSTEM_PROMPT}\n\n---\n\n"
        f"User Input: {user_input}\n"
        f"Context Data: {json.dumps(context_data, ensure_ascii=False)}"
    )

    actual_api_url = get_api_url(API_URL, MODEL_NAME)
    payload = build_payload(MODEL_NAME, user_message)
    payload["stream"] = True

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {TOKEN}",
    }

    print(f"\n{'='*60}")
    print(f"📋 [stream] 使用 {'Gemini' if is_gemini_model(MODEL_NAME) else 'OpenAI'} 格式")
    print(f"🔍 [stream] URL: {actual_api_url}  Model: {MODEL_NAME}")
    print(f"{'='*60}")

    max_retries = 3

    async with httpx.AsyncClient(verify=False, timeout=120.0) as client:
        for attempt in range(max_retries + 1):
            parser = StreamA2UIParser(delimiter=A2UI_DELIMITER)
            full_response = ""
            a2ui_msg_count = 0

            try:
                print(f"\n📡 [stream] 发送请求 (尝试 {attempt+1}/{max_retries+1})")

                async with client.stream("POST", actual_api_url, json=payload, headers=headers) as resp:
                    print(f"✅ [stream] 状态: {resp.status_code}  Content-Type: {resp.headers.get('content-type')}")

                    if resp.status_code == 429:
                        if attempt < max_retries:
                            wait = (2 ** attempt) + 1.0
                            print(f"⚠️ [stream] 限流，等待 {wait}s 后重试...")
                            await asyncio.sleep(wait)
                            continue
                        yield f"event: error\ndata: {json.dumps({'message': 'API 限流，重试次数已用尽'}, ensure_ascii=False)}\n\n"
                        yield "event: done\ndata: {}\n\n"
                        return

                    if resp.status_code != 200:
                        error_body = await resp.aread()
                        error_text = error_body.decode("utf-8")[:1000]
                        print(f"❌ [stream] HTTP {resp.status_code}: {error_text}")
                        yield f"event: error\ndata: {json.dumps({'message': f'HTTP {resp.status_code}: {error_text}'}, ensure_ascii=False)}\n\n"
                        yield "event: done\ndata: {}\n\n"
                        return

                    is_sse = "text/event-stream" in resp.headers.get("content-type", "")

                    # ── 逐 chunk 喂给 StreamA2UIParser ──────────────────────────
                    async def _process_chunk(chunk_text: str):
                        """将一个文本 chunk 喂入 parser，yield 解析出的 SSE 事件（非 async generator，用 list 收集）"""
                        nonlocal a2ui_msg_count
                        msgs = parser.feed(chunk_text)
                        out = []
                        for msg in msgs:
                            if msg["type"] == "text":
                                out.append(f"event: text\ndata: {json.dumps({'content': msg['content']}, ensure_ascii=False)}\n\n")
                            elif msg["type"] == "component":
                                a2ui_msg_count += 1
                                print(f"  ▶ [stream] a2ui_msg #{a2ui_msg_count}: {list(msg['data'].keys())}")
                                out.append(f"event: a2ui_msg\ndata: {json.dumps(msg['data'], ensure_ascii=False)}\n\n")
                        return out

                    if is_sse:
                        print("🌊 [stream] SSE 响应，逐行读取...")
                        async for line in resp.aiter_lines():
                            if not line.strip() or not line.startswith("data: "):
                                continue
                            data_str = line[6:]
                            if data_str.strip() == "[DONE]":
                                break
                            try:
                                chunk_json = json.loads(data_str)
                                chunk_text = ""
                                if "candidates" in chunk_json:
                                    candidates = chunk_json.get("candidates", [])
                                    if candidates:
                                        parts = candidates[0].get("content", {}).get("parts", [])
                                        chunk_text = "".join(p.get("text", "") for p in parts)
                                elif "choices" in chunk_json:
                                    choices = chunk_json.get("choices", [])
                                    if choices:
                                        delta = choices[0].get("delta", {})
                                        chunk_text = delta.get("content", "") or ""
                                if not chunk_text:
                                    continue
                                full_response += chunk_text
                                for event_str in await _process_chunk(chunk_text):
                                    yield event_str
                            except Exception as e:
                                print(f"⚠️ [stream] Chunk 解析失败: {e}")
                                continue
                    else:
                        print("📦 [stream] 非 SSE，读完整响应...")
                        raw_body = ""
                        async for chunk in resp.aiter_text():
                            if chunk:
                                raw_body += chunk
                        # 尝试从标准 JSON 格式中提取 content
                        try:
                            api_result = json.loads(raw_body)
                            if "choices" in api_result:
                                raw_body = api_result["choices"][0]["message"].get("content", "")
                            elif "candidates" in api_result:
                                parts = api_result["candidates"][0]["content"].get("parts", [])
                                raw_body = "".join(p.get("text", "") for p in parts)
                        except json.JSONDecodeError:
                            pass
                        full_response = raw_body
                        for event_str in await _process_chunk(raw_body):
                            yield event_str

                # ── 流结束，处理 parser 缓冲中的剩余内容 ──────────────────────
                for msg in parser.finish():
                    if msg["type"] == "text":
                        yield f"event: text\ndata: {json.dumps({'content': msg['content']}, ensure_ascii=False)}\n\n"
                    elif msg["type"] == "component":
                        a2ui_msg_count += 1
                        print(f"  ▶ [stream] a2ui_msg (finish) #{a2ui_msg_count}: {list(msg['data'].keys())}")
                        yield f"event: a2ui_msg\ndata: {json.dumps(msg['data'], ensure_ascii=False)}\n\n"

                print(f"✅ [stream] 完成，共推送 {a2ui_msg_count} 条 a2ui_msg")
                yield f"event: a2ui_done\ndata: {json.dumps({'count': a2ui_msg_count}, ensure_ascii=False)}\n\n"

                # 保存日志（使用原始 full_response）
                parsed_log = extract_a2ui_response(full_response)
                save_llm_response(user_input, full_response, parsed_log, request_type)

                yield "event: done\ndata: {}\n\n"
                return

            except Exception as e:
                import traceback
                traceback.print_exc()
                if attempt < max_retries:
                    print(f"⚠️ [stream] 请求异常，准备重试: {e}")
                    continue
                yield f"event: error\ndata: {json.dumps({'message': f'请求异常: {str(e)}'}, ensure_ascii=False)}\n\n"
                yield "event: done\ndata: {}\n\n"
                return

    yield f"event: error\ndata: {json.dumps({'message': '所有重试均失败'}, ensure_ascii=False)}\n\n"
    yield "event: done\ndata: {}\n\n"


# ================= API 路由 =================
@app.post("/api/chat/stream")
async def chat_stream_endpoint(request: ChatRequest):
    """流式聊天端点：通过 SSE 逐组件推送 A2UI，实现真正的流式 UI 生成"""
    print(f"\n{'='*60}")
    print(f"📨 [stream] 收到流式请求: {request.user_input}")
    print(f"{'='*60}")
    return StreamingResponse(
        call_llm_stream_service(request.user_input, request.context_data or {}, "chat_stream"),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.post("/api/chat")
async def chat_endpoint(request: ChatRequest):
    """处理聊天请求"""
    print(f"\n{'='*60}")
    print(f"📨 收到聊天请求: {request.user_input}")
    print(f"{'='*60}")
    
    result = await call_llm_service(request.user_input, request.context_data, request_type="chat")
    if not result['success']:
        raise HTTPException(status_code=500, detail=result['error_log'])
    return result['data']

@app.post("/api/action")
async def action_endpoint(request: Request):
    """处理 A2UI Action 请求（仅支持 v0.9）"""
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    try:
        normalized = parse_action_payload(payload)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    action_name = normalized["action_name"]
    context = normalized["context"]
    surface_id = normalized["surface_id"]
    source_component_id = normalized["source_component_id"]
    version = normalized["version"]

    action_input = f"ACTION: {action_name}"
    if context:
        context_str = ", ".join([f'{k}=\"{v}\"' for k, v in context.items()])
        action_input += f" (context: {context_str})"
    if surface_id:
        action_input += f" (from surface: {surface_id})"
    if source_component_id:
        action_input += f" (source component: {source_component_id})"

    print(f"\n{'='*60}")
    print(f"🎯 收到动作请求: {action_name}")
    print(f"   版本: {version}")
    print(f"   surfaceId: {surface_id}")
    print(f"   sourceComponentId: {source_component_id}")
    print(f"   上下文: {context}")
    print(f"{'='*60}")

    result = await call_llm_service(action_input, context, request_type="action")
    if not result['success']:
        raise HTTPException(status_code=500, detail=result['error_log'])
    return result['data']

@app.get("/")
async def get_index():
    """返回前端页面"""
    static_dir = os.path.join(os.path.dirname(__file__), "static")
    index_path = os.path.join(static_dir, "index.html")
    
    if os.path.exists(index_path):
        with open(index_path, "r", encoding="utf-8") as f:
            html_content = f.read()
        return HTMLResponse(content=html_content)
    else:
        return HTMLResponse(content="<h1>A2UI v2 Server Running</h1><p>index.html not found</p>")

@app.get("/health")
async def health_check():
    """健康检查"""
    return {"status": "ok", "version": "2.0"}

@app.get("/api/logs")
async def list_logs():
    """列出所有日志文件"""
    logs = []
    if os.path.exists(LOG_DIR):
        for filename in sorted(os.listdir(LOG_DIR), reverse=True):
            if filename.endswith(".json"):
                filepath = os.path.join(LOG_DIR, filename)
                logs.append({
                    "filename": filename,
                    "size": os.path.getsize(filepath),
                    "modified": datetime.fromtimestamp(os.path.getmtime(filepath)).isoformat()
                })
    return {"logs": logs, "total": len(logs)}

@app.get("/api/logs/{filename}")
async def get_log(filename: str):
    """获取指定日志文件内容"""
    filepath = os.path.join(LOG_DIR, filename)
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="Log file not found")
    
    with open(filepath, "r", encoding="utf-8") as f:
        return json.load(f)

@app.get("/api/logs/latest/a2ui")
async def get_latest_a2ui():
    """获取最新的 A2UI JSON"""
    if os.path.exists(LOG_DIR):
        files = sorted([f for f in os.listdir(LOG_DIR) if f.endswith(".json")], reverse=True)
        if files:
            filepath = os.path.join(LOG_DIR, files[0])
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
                return {
                    "filename": files[0],
                    "timestamp": data.get("timestamp"),
                    "a2ui": data.get("parsed", {}).get("a2ui", [])
                }
    raise HTTPException(status_code=404, detail="No logs found")

# ================= 启动 =================
if __name__ == "__main__":
    print("""
    ╔═══════════════════════════════════════╗
    ║       A2UI v2 - Gift Assistant        ║
    ║   基于 JDGenUI Catalog v0.8           ║
    ╚═══════════════════════════════════════╝
    """)
    print_config()
    model_info = get_model_info(MODEL_NAME)
    print(f"    🤖 当前模型: {MODEL_NAME}")
    print(f"    📊 配额: {model_info.get('rpm', '?')} RPM / {model_info.get('tpm', '?')} TPM")
    print(f"    🌐 访问地址: http://localhost:8001")
    print("")
    uvicorn.run("main:app", host="0.0.0.0", port=8001, reload=True)

