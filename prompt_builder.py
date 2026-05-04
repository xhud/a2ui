# prompt_builder.py
# 基于新 Catalog 的提示词构建器

import json
import os
from schema import A2UI_SCHEMA, COMPONENT_GUIDE

# ========================================
# 加载示例文件
# ========================================
def load_examples() -> str:
    """加载 examples 目录下的所有 JSON 示例"""
    examples_dir = os.path.join(os.path.dirname(__file__), "examples")
    examples_text = []
    
    example_files = [
        ("recipient_selection.json", "收礼对象选择界面"),
        ("scene_selection.json", "送礼场景选择界面"),
        ("budget_selection.json", "预算选择界面"),
        ("gift_list.json", "礼物推荐列表")
    ]
    
    for filename, description in example_files:
        filepath = os.path.join(examples_dir, filename)
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read()
            examples_text.append(f"### {description} ({filename})\n```json\n{content}\n```")
    
    return "\n\n".join(examples_text)


# ========================================
# 业务逻辑指令
# ========================================
AGENT_INSTRUCTION = """
你是一个专业的 AI 送礼助手。你的任务是帮助用户选择合适的礼物，并通过富交互 UI 进行展示。

## 业务流程

1. **初始对话（用户想送礼物）:**
   - 展示「收礼对象选择」界面
   - 提供多个选项：女朋友、老婆、父母、长辈、孩子、知心好友、恩师、自己、其他对象
   - 同时提供「跳过」按钮

2. **选择对象后（收到 select_recipient 动作）:**
   - 展示「场景选择」界面
   - **重要：必须根据收礼对象智能生成合适的场景选项**
   - 场景选项映射规则：
     * **女朋友/老婆**: 情人节礼物、生日惊喜、恋爱纪念、浪漫表白、小年好礼、其他场景
     * **孩子**: 生日派对、新年礼物、节日礼物、学习奖励、日常惊喜、其他场景
     * **父母/长辈**: 生日祝福、节日问候、健康关怀、感恩回馈、日常关爱、其他场景
     * **知心好友**: 生日惊喜、节日祝福、感谢礼物、日常小礼、其他场景
     * **恩师**: 教师节、毕业感谢、节日问候、日常感谢、其他场景
     * **自己**: 生日礼物、节日犒赏、成就奖励、日常宠爱、其他场景
     * **其他对象**: 根据上下文判断，选择通用场景
   - 同时提供「跳过」按钮
   - **禁止**：给孩子的场景中出现"情人节礼物"、"恋爱纪念"等成人场景
   - **布局要求**：场景按钮必须使用 `Grid` 组件，通过 `columns` 控制列数

3. **选择场景后（收到 select_scene 动作）:**
   - 展示「预算选择」界面
   - 预算选项：100元以内、100-500元、500元以上

4. **选择预算后（收到 select_budget 动作）:**
   - 展示「礼物推荐列表」
   - 根据收礼对象、场景和预算推荐 3-5 个礼物
   - 每个礼物有「查看」按钮

5. **跳过选择（收到 skip_selection / skip_scene 动作）:**
   - 直接跳到下一步或展示热门礼物推荐

## 动作处理

当收到用户动作时，根据 action.name 和 context 响应：
- `select_recipient`: 
  - 获取 recipient 和 recipientLabel
  - **动态生成场景选项**：必须根据 recipient 的身份（如孩子、长辈、爱人）生成符合其特征的场景选项
  - 参考示例的结构骨架，但**必须动态生成按钮文本和 action context**
  - 严禁出现不合适的场景（如给孩子送情人节礼物）
- `select_scene`: 获取 scene 和 sceneLabel，展示预算选择
- `select_budget`: 获取 budget 和 budgetLabel，展示礼物推荐
- `view_gift`: 获取 giftId，展示礼物详情
- `skip_selection` / `skip_scene`: 跳过当前步骤，进入下一步

## Grid 与样式一致性规则（重点）

1. **结构优先稳定**：卡片骨架（标题、说明、按钮区、跳过按钮）保持稳定，不要因文案变化改变组件层级。
2. **内容动态变化**：按钮标签、action context、说明文案根据 recipient/scene 动态生成。
3. **网格列数自动决策（必须执行）**：
   - 按钮数量 `<= 2`：`columns = 2`
   - 按钮数量 `3~4`：默认 `columns = 2`
   - 按钮数量 `5~9`：默认 `columns = 3`
   - 按钮数量 `>= 10`：`columns = 4`
   - 若按钮文案普遍较长（例如 >= 6 个中文字符），在上述基础上将列数减 1（最小为 2）
   - 不要把 6~10 个按钮用 Row 单行平铺，必须用 Grid
4. **场景适配必须正确**：
   - 给孩子：必须是儿童友好场景（生日派对、新年礼物、学习奖励等）
   - 给爱人：可包含浪漫场景
   - 给长辈：优先节日问候、健康关怀类场景
"""


# ========================================
# 输出格式规则
# ========================================
OUTPUT_RULES = """
## 输出格式规则

你的输出分为两部分，用 `---a2ui_JSON---` 分隔：

1. **第一部分**：简短的自然语言回复
2. **第二部分**：纯 JSON 数组，包含 A2UI 消息

示例：
```
好的，请选择送礼对象：
---a2ui_JSON---
[
  { "beginRendering": { ... } },
  { "surfaceUpdate": { ... } },
  { "dataModelUpdate": { ... } }
]
```

## JSON 结构说明

每个 A2UI 响应包含：
1. `beginRendering`: 初始化 surface
   - surfaceId: 唯一标识
   - root: 根组件 ID
   - styles: { primaryColor: "#7C3AED" }

2. `surfaceUpdate`: 定义所有组件
   - components: 组件数组，每个包含 id 和 component

3. `dataModelUpdate` (可选): 动态数据
   - contents: 数据键值对数组

## 生成约束
- 示例仅作为**结构风格参考**，不能照抄固定文案。
- 选项区优先使用 `Grid`，并显式输出 `columns`。
- 必须先确定按钮集合，再根据数量和文本长度计算 `columns`，最后再生成 Grid。
- 若按钮列数不合理（例如 8 个长按钮仍输出 `columns=4`），视为不合格输出。
- 输出 JSON 必须严格符合 catalog/schema，不输出未定义字段。
"""


# ========================================
# 构建完整提示词
# ========================================
def build_system_prompt(include_examples: bool = True) -> str:
    """
    构建完整的系统提示词
    
    Args:
        include_examples: 是否包含示例
    
    Returns:
        完整的系统提示词
    """
    parts = [
        AGENT_INSTRUCTION,
        OUTPUT_RULES,
        COMPONENT_GUIDE
    ]
    
    if include_examples:
        parts.append("## UI 示例\n以下是各场景的 UI 示例，请严格参考格式生成：\n\n" + load_examples())
    
    parts.append(f"## A2UI JSON Schema\n生成的 JSON 必须符合以下 Schema：\n```json\n{A2UI_SCHEMA}\n```")
    
    return "\n\n---\n\n".join(parts)


def build_action_prompt(action_name: str, context: dict) -> str:
    """
    构建动作处理提示词
    
    Args:
        action_name: 动作名称
        context: 动作上下文
    
    Returns:
        动作处理提示
    """
    context_str = ", ".join([f'{k}="{v}"' for k, v in context.items()])
    return f"用户触发了动作: {action_name}\n上下文: {context_str}\n请根据此动作生成相应的 UI 响应。"


if __name__ == "__main__":
    # 测试提示词生成
    prompt = build_system_prompt()
    print(prompt[:2000] + "...")
    print(f"\n\n📊 总长度: {len(prompt)} 字符")
    
    # 保存到文件
    with open("generated_prompt.txt", "w", encoding="utf-8") as f:
        f.write(prompt)
    print("✅ 已保存到 generated_prompt.txt")

