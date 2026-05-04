# config.py
# A2UI v2 配置文件

import os

# ================= 可用模型列表 =================
AVAILABLE_MODELS = {
    # DeepSeek 系列（官方 API: https://api.deepseek.com）
    "deepseek-v4-pro": {"name": "DeepSeek-V4-Pro", "rpm": 60000, "tpm": 8000000},
    "deepseek-chat": {"name": "DeepSeek-Chat (V3)", "rpm": 60000, "tpm": 8000000},
    "deepseek-reasoner": {"name": "DeepSeek-Reasoner (R1)", "rpm": 60000, "tpm": 8000000},
    "deepseek-v3": {"name": "DeepSeek-V3", "rpm": 30000, "tpm": 1000000},
    "deepseek-r1": {"name": "DeepSeek-R1", "rpm": 10000, "tpm": 600000},
    "deepseek-v3-1-250821": {"name": "DeepSeek-V3.1", "rpm": 30000, "tpm": 5000000},
    "DeepSeek-V3.2-Exp": {"name": "DeepSeek-V3.2-Exp", "rpm": 2000, "tpm": 1200000},
    "DeepSeek-V3.2": {"name": "DeepSeek-V3.2", "rpm": 1000, "tpm": 2200000},
    "DeepSeek-OCR": {"name": "DeepSeek-OCR", "rpm": 150, "tpm": 90000},
    
    # Gemini 系列
    "Gemini-2.5-pro": {"name": "Gemini-2.5-pro", "rpm": 45000, "tpm": 150000000},
    "Gemini-2.5-flash": {"name": "Gemini-2.5-flash", "rpm": 3000, "tpm": 10000000},
    "Gemini-2.5-flash-image-preview": {"name": "Gemini-2.5-flash-image-preview", "rpm": 30000, "tpm": 10000000},
    "Gemini 3-Pro-Preview": {"name": "Gemini 3-Pro-Preview", "rpm": 30000, "tpm": 10000000},
    "Gemini-3-Flash-Preview": {"name": "Gemini-3-Flash-Preview", "rpm": 30000, "tpm": 10000000},
    
    # Qwen 系列
    "Qwen3-235B-A22B": {"name": "Qwen3-235B-A22B", "rpm": 750, "tpm": 4500000},
    "Qwen3-8B": {"name": "Qwen3-8B", "rpm": 1200, "tpm": 3000000},
    "Qwen3-Embedding-8B": {"name": "Qwen3-Embedding-8B", "rpm": 60000, "tpm": 50000000},
    "Qwen3-Reranker-8B": {"name": "Qwen3-Reranker-8B", "rpm": 24000, "tpm": 18000000},
    
    # Kimi 系列
    "Kimi-K2": {"name": "Kimi-K2", "rpm": 2400, "tpm": 10000000},
    "kimi-k2-250905": {"name": "Kimi-K2-250905", "rpm": 20900, "tpm": 35000000},
    "Kimi-K2.5": {"name": "Kimi-K2.5", "rpm": 2400, "tpm": 10000000},
    
    # GLM 系列
    "GLM-4.5": {"name": "GLM-4.5", "rpm": 2400, "tpm": 150000},
    "GLM-4.7": {"name": "GLM-4.7", "rpm": 420, "tpm": 20000000},
    
    # 其他
    "ernie-4.5-21b-a3b-pt": {"name": "ERNIE-4.5-21B-A3B", "rpm": 2400, "tpm": 150000},
    "gpt-5": {"name": "gpt-5", "rpm": 235000, "tpm": 23500000},
    "doubao-seed-1.6-250615": {"name": "Doubao-Seed-1.6", "rpm": 30000, "tpm": 5000000},
    "internvl3-38b": {"name": "internvl3-38b", "rpm": 750, "tpm": 2000000},
}

# 推荐模型（高配额、稳定）
RECOMMENDED_MODELS = [
    "Gemini-3-Flash-Preview",  # 30000 RPM, 快速稳定
    "Gemini-2.5-flash",        # 适合快速测试
    "deepseek-v3",             # 30000 RPM
    "kimi-k2-250905",          # 20900 RPM, 高配额
    "gpt-5",                   # 235000 RPM, 超高配额
]

# ================= 当前配置 =================
# LLM API 配置（DeepSeek 官方 API，OpenAI 兼容格式）
LLM_API_URL = os.getenv("LLM_API_URL", "https://api.deepseek.com")
LLM_API_TOKEN = os.getenv("LLM_API_TOKEN", "")

# 默认使用的模型（可从 AVAILABLE_MODELS 中选择）
# LLM_MODEL_NAME = os.getenv("LLM_MODEL_NAME", "deepseek-v4-pro")
LLM_MODEL_NAME = os.getenv("LLM_MODEL_NAME", "deepseek-chat")
# LLM_MODEL_NAME = os.getenv("LLM_MODEL_NAME", "Gemini-3-Flash-Preview")

# 是否开启流式输出 (对于支持流式的模型)
LLM_STREAM = os.getenv("LLM_STREAM", "True").lower() == "true"

# 服务器配置
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8001"))

# A2UI 配置
A2UI_DELIMITER = "---a2ui_JSON---"
PRIMARY_COLOR = "#7C3AED"

# ================= 辅助函数 =================
def get_model_info(model_name: str) -> dict:
    """获取模型信息"""
    return AVAILABLE_MODELS.get(model_name, {"name": model_name, "rpm": "unknown", "tpm": "unknown"})

def list_models():
    """列出所有可用模型"""
    print("\n📋 可用模型列表:")
    print("-" * 70)
    print(f"{'模型名称':<30} {'RPM':<12} {'TPM':<15}")
    print("-" * 70)
    for model_id, info in AVAILABLE_MODELS.items():
        rpm = f"{info['rpm']:,}"
        tpm = f"{info['tpm']:,}"
        print(f"{model_id:<30} {rpm:<12} {tpm:<15}")
    print("-" * 70)
    print(f"\n⭐ 推荐模型: {', '.join(RECOMMENDED_MODELS)}")

def print_config():
    """打印当前配置"""
    model_info = get_model_info(LLM_MODEL_NAME)
    print(f"""
    ╔═══════════════════════════════════════════════════════════╗
    ║              A2UI v2 Configuration                        ║
    ╠═══════════════════════════════════════════════════════════╣
    ║ API URL: {LLM_API_URL[:45]}...
    ║ Model:   {LLM_MODEL_NAME} ({model_info.get('rpm', '?')} RPM)
    ║ Server:  {HOST}:{PORT}
    ╚═══════════════════════════════════════════════════════════╝
    """)

if __name__ == "__main__":
    list_models()
    print("\n")
    print_config()
