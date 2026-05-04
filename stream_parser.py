# stream_parser.py
# A2UI 流式解析器 - 逐步解析流式接收的 A2UI JSON 数据

import json
import re

from typing import List, Dict, Optional
from enum import Enum



class ParserState(Enum):
    """解析器状态"""
    READING_TEXT = 1      # 正在读取文本部分
    FOUND_DELIMITER = 2   # 发现分隔符
    READING_JSON = 3      # 正在读取 JSON 部分


class StreamA2UIParser:
    """
    流式 A2UI 解析器
    
    功能：
    1. 接收流式文本 chunk
    2. 识别文本部分和 A2UI JSON 部分
    3. 逐个提取完整的 A2UI 组件消息
    4. 支持增量式解析，无需等待完整响应
    """
    
    def __init__(self, delimiter: str = "---a2ui_JSON---"):
        self.delimiter = delimiter
        self.buffer = ""
        self.state = ParserState.READING_TEXT
        self.text_content = ""
        self.json_buffer = ""
        self.brace_count = 0  # 大括号计数
        self.bracket_count = 0  # 中括号计数
        self.in_string = False  # 是否在字符串中
        self.escape_next = False  # 下一个字符是否被转义
        self.text_yielded = False  # 文本部分是否已经 yield
        
        # 用于识别 surfaceUpdate 结构并实现增量下发
        self.current_object_start = 0  # 当前对象在 json_buffer 中的起始位置
        self.cached_surface_id = None  # 缓存的 surfaceId
        self.in_components_array = False  # 是否在 components 数组中
        self.components_brace_level = 0  # components 数组内的大括号层级
        self._surface_incremental_done = False  # 当前顶层对象是否已通过增量方式完整处理
        
    def feed(self, chunk: str) -> List[Dict]:
        """
        喂入文本 chunk，返回识别出的完整消息列表
        
        Args:
            chunk: 文本片段
            
        Returns:
            完整的 A2UI 组件消息列表
        """
        self.buffer += chunk
        messages = []
        
        # 检查是否遇到分隔符
        if self.state == ParserState.READING_TEXT:
            if self.delimiter in self.buffer:
                # 分割文本和 JSON 部分
                parts = self.buffer.split(self.delimiter, 1)
                self.text_content = parts[0].strip()
                self.buffer = parts[1] if len(parts) > 1 else ""
                self.state = ParserState.READING_JSON
                
                # 如果有文本内容，返回文本消息
                if self.text_content and not self.text_yielded:
                    messages.append({
                        "type": "text",
                        "content": self.text_content
                    })
                    self.text_yielded = True
        
        # 解析 JSON 部分
        if self.state == ParserState.READING_JSON:
            extracted = self._extract_json_objects()
            messages.extend(extracted)
        
        return messages
    
    def _extract_json_objects(self) -> List[Dict]:
        """
        从 buffer 中提取完整的 JSON 对象
        支持增量识别 surfaceUpdate 中的每个 component 并逐个下发
        
        Returns:
            提取出的 A2UI 组件消息列表
        """
        messages = []
        
        # 清理开头的空白和 markdown 代码块标记
        self.buffer = self.buffer.lstrip()
        if self.buffer.startswith('```json') or self.buffer.startswith('```'):
            # 移除代码块开始标记
            self.buffer = re.sub(r'^```(?:json)?\s*', '', self.buffer)
        
        # 查找 JSON 数组开始
        if self.json_buffer == "" and self.buffer.startswith('['):
            self.json_buffer = '['
            self.buffer = self.buffer[1:]
            self.bracket_count = 1
        
        # 逐字符解析
        i = 0
        while i < len(self.buffer):
            char = self.buffer[i]
            
            # 处理转义字符
            if self.escape_next:
                self.json_buffer += char
                self.escape_next = False
                i += 1
                continue
            
            if char == '\\':
                self.escape_next = True
                self.json_buffer += char
                i += 1
                continue
            
            # 处理字符串
            if char == '"':
                self.in_string = not self.in_string
                self.json_buffer += char
                i += 1
                continue
            
            # 如果在字符串中，直接添加
            if self.in_string:
                self.json_buffer += char
                i += 1
                continue
            
            # 处理大括号和中括号（不在字符串中时）
            if char == '{':
                self.brace_count += 1
                self.json_buffer += char
                
                # 如果在 components 数组中，记录层级
                if self.in_components_array:
                    self.components_brace_level += 1
                    
            elif char == '}':
                self.brace_count -= 1
                self.json_buffer += char
                
                # 如果在 components 数组中，检查是否完成一个 component
                if self.in_components_array and self.components_brace_level > 0:
                    self.components_brace_level -= 1
                    
                    # 完成了一个 component 对象
                    if self.components_brace_level == 0:
                        # 提取这个 component
                        comp_obj = self._extract_component_object()
                        if comp_obj and self.cached_surface_id is not None:
                            comp_id = comp_obj.get("id", "unknown")
                            print(f"  ⚡ 实时提取组件: id={comp_id}, surfaceId={self.cached_surface_id}")
                            # 立即返回包装好的消息
                            messages.append({
                                "type": "component",
                                "data": {
                                    "surfaceUpdate": {
                                        "surfaceId": self.cached_surface_id,
                                        "components": [comp_obj]
                                    }
                                }
                            })
                
                # 检查是否完成顶层对象
                elif self.brace_count == 0 and self.bracket_count > 0:
                    if self._surface_incremental_done:
                        # 该对象已通过增量方式逐组件处理完毕，json_buffer 已被掏空
                        # 直接清理缓冲区，无需再尝试解析（避免 [,,,] 导致的 JSON 报错）
                        self._extract_last_object()
                        self._surface_incremental_done = False
                    else:
                        # 提取对象
                        obj_match = self._extract_last_object()
                        if obj_match:
                            try:
                                obj = json.loads(obj_match)
                                # 其他类型（beginRendering、dataModelUpdate）直接返回
                                messages.append({
                                    "type": "component",
                                    "data": obj
                                })
                            except json.JSONDecodeError as e:
                                print(f"⚠️ JSON 解析失败: {e}")
                                return None

            elif char == '[':
                self.bracket_count += 1
                self.json_buffer += char
                
                # 检查是否进入 components 数组
                if not self.in_components_array:
                    self._check_for_components_array()
                    
            elif char == ']':
                self.bracket_count -= 1
                self.json_buffer += char
                
                # 检查是否退出 components 数组
                if self.in_components_array:
                    # 简单判断：如果 brace_count 相对较小，可能退出了 components
                    if self.brace_count <= 1:
                        self.in_components_array = False
                        self.cached_surface_id = None
                
                # JSON 数组结束
                if self.bracket_count == 0:
                    # 解析完成，清空 buffer
                    self.buffer = self.buffer[i+1:]
                    self.json_buffer = ""
                    return messages
            else:
                self.json_buffer += char
            
            i += 1
        
        # 消费掉已处理的部分
        self.buffer = ""
        
        return messages
    
    def _check_for_components_array(self):
        """
        检查是否刚进入 surfaceUpdate 的 components 数组
        如果是，则提取 surfaceId 并设置状态
        """
        # 向后查找最近的键名，检查是否是 "components"
        # 匹配模式：  "components" : [
        search_text = self.json_buffer[-100:] if len(self.json_buffer) > 100 else self.json_buffer
        
        # 检查是否刚好匹配到 "components" : [
        if re.search(r'"components"\s*:\s*\[$', search_text):
            # 在整个 json_buffer 中查找 surfaceId
            surface_id_match = re.search(r'"surfaceId"\s*:\s*"([^"]+)"', self.json_buffer)
            if surface_id_match:
                self.cached_surface_id = surface_id_match.group(1)
                self.in_components_array = True
                self.components_brace_level = 0
                self._surface_incremental_done = True  # 标记本顶层对象将通过增量方式处理
                print(f"识别到 surfaceUpdate，surfaceId={self.cached_surface_id}，开始逐个提取组件")
    
    def _extract_component_object(self) -> Optional[Dict]:
        """
        从 json_buffer 中提取最后一个完整的 component 对象
        
        Returns:
            component 对象（{"id": "xxx", "component": {...}}），如果提取失败返回 None
        """
        # 从后往前找到最后一个完整的对象
        brace_count = 0
        start_pos = -1
        
        for i in range(len(self.json_buffer) - 1, -1, -1):
            char = self.json_buffer[i]
            if char == '}':
                brace_count += 1
            elif char == '{':
                brace_count -= 1
                if brace_count == 0:
                    start_pos = i
                    break
        
        if start_pos == -1:
            return None
        
        # 提取对象字符串
        obj_str = self.json_buffer[start_pos:].strip().rstrip(',').strip()
        
        try:
            comp_obj = json.loads(obj_str)
            
            # 清理 json_buffer，移除已提取的对象
            self.json_buffer = self.json_buffer[:start_pos].rstrip()
            if self.json_buffer and not self.json_buffer.endswith(','):
                self.json_buffer += ','
            
            return comp_obj
        except json.JSONDecodeError as e:
            print(f"⚠️ 提取 component 失败: {e}")
            return None
    
    def _extract_last_object(self) -> Optional[str]:
        """
        从 json_buffer 中提取最后一个完整的对象
        
        Returns:
            JSON 对象字符串，如果提取失败返回 None
        """
        # 找到最后一个完整对象的起始位置
        # 从后往前找第一个 { ，然后向前找到匹配的 {
        brace_count = 0
        start_pos = -1
        
        for i in range(len(self.json_buffer) - 1, -1, -1):
            char = self.json_buffer[i]
            if char == '}':
                brace_count += 1
            elif char == '{':
                brace_count -= 1
                if brace_count == 0:
                    start_pos = i
                    break
        
        if start_pos == -1:
            return None
        
        # 提取对象
        end_pos = len(self.json_buffer)
        obj_str = self.json_buffer[start_pos:end_pos].strip()
        
        # 移除尾部的逗号和空白
        obj_str = obj_str.rstrip(',').strip()
        
        # 清理 json_buffer，保留未处理的部分
        # 保留开始的 '[' 和逗号
        remaining = self.json_buffer[:start_pos].rstrip()
        if remaining and not remaining.endswith(','):
            self.json_buffer = remaining + ','
        else:
            self.json_buffer = remaining
        
        return obj_str
    
    def finish(self) -> List[Dict]:
        """
        完成解析，返回剩余的消息
        
        Returns:
            剩余的消息列表
        """
        messages = []
        
        # 如果还在读取文本阶段，返回文本
        if self.state == ParserState.READING_TEXT and self.buffer.strip():
            messages.append({
                "type": "text",
                "content": self.buffer.strip()
            })
        
        # 如果有未处理的 JSON，尝试解析
        elif self.state == ParserState.READING_JSON and self.json_buffer:
            # 尝试补全 JSON 数组
            json_str = self.json_buffer.rstrip(',').strip()
            if json_str and not json_str.endswith(']'):
                json_str += ']'
            
            try:
                data = json.loads(json_str)
                if isinstance(data, list):
                    for item in data:
                        # 检查是否是 surfaceUpdate，如果是则拆分
                        if "surfaceUpdate" in item:
                            surface_update = item["surfaceUpdate"]
                            surface_id = surface_update.get("surfaceId", "")
                            components_list = surface_update.get("components", [])
                            
                            for comp in components_list:
                                messages.append({
                                    "type": "component",
                                    "data": {
                                        "surfaceUpdate": {
                                            "surfaceId": surface_id,
                                            "components": [comp]
                                        }
                                    }
                                })
                        else:
                            messages.append({
                                "type": "component",
                                "data": item
                            })
                else:
                    # 单个对象，也检查是否需要拆分
                    if "surfaceUpdate" in data:
                        surface_update = data["surfaceUpdate"]
                        surface_id = surface_update.get("surfaceId", "")
                        components_list = surface_update.get("components", [])
                        
                        for comp in components_list:
                            messages.append({
                                "type": "component",
                                "data": {
                                    "surfaceUpdate": {
                                        "surfaceId": surface_id,
                                        "components": [comp]
                                    }
                                }
                            })
                    else:
                        messages.append({
                            "type": "component",
                            "data": data
                        })
            except json.JSONDecodeError as e:
                print(f"⚠️ 最终 JSON 解析失败: {e}")
        
        return messages


if __name__ == "__main__":
    # 模拟模型流式返回的 chunks（实际使用时替换为真实的流对象迭代）
    mock_stream = [
        "好的，我来帮你渲染这个界面。\n",  #chunk1
        "---a2ui_JSON---\n",   #chunk2
        '[{"surfaceUpdate": {"surfaceId": "main", "components": [',  #chunk3
        '{"id": "btn1", "component": {"type": "Button", "props": {"label": "点击我"}}}',     #chunk4
        "]}}]",  #chunk5
    ]

    parser = StreamA2UIParser()

    # 遍历模型流式返回的每个 chunk，喂入解析器
    for chunk in mock_stream:
        messages = parser.feed(chunk)
        for msg in messages:
            if msg["type"] == "text":
                print("文本:", msg["content"])
            elif msg["type"] == "component":
                print("组件:", msg["data"])

    # 流结束后，处理缓冲区中剩余的内容
    for msg in parser.finish():
        if msg["type"] == "text":
            print("文本:", msg["content"])
        elif msg["type"] == "component":
            print("组件:", msg["data"])
