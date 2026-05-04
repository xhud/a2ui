# schema.py
# 基于新版 catalog.json（含 Grid）的 A2UI JSON Schema 定义

A2UI_SCHEMA = r'''
{
  "title": "A2UI Message Schema (v0.8)",
  "description": "基于 JDGenUI Catalog v0.8 的 A2UI 消息格式定义（含 Grid）",
  "type": "array",
  "items": {
    "type": "object",
    "properties": {
      "beginRendering": {
        "type": "object",
        "properties": {
          "surfaceId": { "type": "string" },
          "root": { "type": "string" },
          "styles": {
            "type": "object",
            "properties": {
              "primaryColor": { "type": "string", "pattern": "^#[0-9a-fA-F]{6}$" }
            }
          }
        },
        "required": ["surfaceId", "root"]
      },
      "surfaceUpdate": {
        "type": "object",
        "properties": {
          "surfaceId": { "type": "string" },
          "components": {
            "type": "array",
            "items": {
              "type": "object",
              "properties": {
                "id": { "type": "string" },
                "component": {
                  "type": "object",
                  "properties": {
                    "Column": { "$ref": "#/definitions/Column" },
                    "Row": { "$ref": "#/definitions/Row" },
                    "Grid": { "$ref": "#/definitions/Grid" },
                    "Text": { "$ref": "#/definitions/Text" },
                    "Image": { "$ref": "#/definitions/Image" },
                    "Card": { "$ref": "#/definitions/Card" },
                    "Button": { "$ref": "#/definitions/Button" }
                  }
                }
              },
              "required": ["id", "component"]
            }
          }
        },
        "required": ["surfaceId", "components"]
      },
      "dataModelUpdate": {
        "type": "object",
        "properties": {
          "surfaceId": { "type": "string" },
          "path": { "type": "string" },
          "contents": {
            "type": "array",
            "items": {
              "type": "object",
              "properties": {
                "key": { "type": "string" },
                "valueString": { "type": "string" },
                "valueNumber": { "type": "number" },
                "valueBoolean": { "type": "boolean" },
                "valueMap": { "type": "array" }
              },
              "required": ["key"]
            }
          }
        },
        "required": ["surfaceId", "contents"]
      }
    }
  },
  "definitions": {
    "TextValue": {
      "type": "object",
      "properties": {
        "literalString": { "type": "string" },
        "path": { "type": "string" }
      }
    },
    "Children": {
      "type": "object",
      "properties": {
        "explicitList": { "type": "array", "items": { "type": "string" } },
        "template": {
          "type": "object",
          "properties": {
            "componentId": { "type": "string" },
            "dataBinding": { "type": "string" }
          },
          "required": ["componentId", "dataBinding"]
        }
      }
    },
    "Column": {
      "type": "object",
      "properties": {
        "children": { "$ref": "#/definitions/Children" },
        "alignment": { "type": "string", "enum": ["start", "center", "end", "stretch"] },
        "distribution": { "type": "string", "enum": ["start", "center", "end", "spaceBetween", "spaceAround", "spaceEvenly"] }
      },
      "required": ["children"]
    },
    "Row": {
      "type": "object",
      "properties": {
        "children": { "$ref": "#/definitions/Children" },
        "alignment": { "type": "string", "enum": ["start", "center", "end", "stretch"] },
        "distribution": { "type": "string", "enum": ["start", "center", "end", "spaceBetween", "spaceAround", "spaceEvenly"] }
      },
      "required": ["children"]
    },
    "Grid": {
      "type": "object",
      "properties": {
        "children": { "$ref": "#/definitions/Children" },
        "columns": { "type": "number" }
      },
      "required": ["children", "columns"]
    },
    "Text": {
      "type": "object",
      "properties": {
        "text": { "$ref": "#/definitions/TextValue" },
        "usageHint": { "type": "string", "enum": ["h1", "h2", "h3", "h4", "h5", "body", "caption"] }
      },
      "required": ["text"]
    },
    "Image": {
      "type": "object",
      "properties": {
        "url": { "$ref": "#/definitions/TextValue" },
        "fit": { "type": "string", "enum": ["cover", "contain", "fill", "none"] },
        "usageHint": { "type": "string", "enum": ["icon", "avatar", "smallFeature", "mediumFeature", "largeFeature", "header"] }
      },
      "required": ["url"]
    },
    "Card": {
      "type": "object",
      "properties": {
        "child": { "type": "string" }
      },
      "required": ["child"]
    },
    "Button": {
      "type": "object",
      "properties": {
        "text": { "$ref": "#/definitions/TextValue" },
        "action": {
          "type": "object",
          "properties": {
            "name": { "type": "string" },
            "context": {
              "type": "array",
              "items": {
                "type": "object",
                "properties": {
                  "key": { "type": "string" },
                  "value": { "$ref": "#/definitions/TextValue" }
                },
                "required": ["key", "value"]
              }
            }
          },
          "required": ["name"]
        }
      },
      "required": ["text", "action"]
    }
  }
}
'''

COMPONENT_GUIDE = """
## A2UI 组件使用指南（新版 Catalog）

### 可用组件
1. **Column**: 垂直布局，支持 `children`、`alignment`、`distribution`
2. **Row**: 水平布局，支持 `children`、`alignment`、`distribution`
3. **Grid**: 网格布局，支持 `children` 与 `columns`（核心用于控制按钮列数）
4. **Text**: 文本组件，`text` + `usageHint`
5. **Image**: 图片组件，`url` + `fit` + `usageHint`
6. **Card**: 卡片容器，`child`
7. **Button**: 按钮组件，必须包含 `text` 和 `action`

### Grid 使用规则
- 选项按钮优先使用 `Grid`，不要手写多层 Row 模拟网格
- `columns=3`：短标签、多选项（默认）
- `columns=2`：标签较长，避免拥挤
- `columns=1`：强调型单列列表

### 关键约束
- 每个组件必须有唯一 `id`
- 子组件通过 `id` 引用
- 动态文本/数据必须通过 `path`
- `Button` 必须有 `text` 与 `action`
"""

if __name__ == "__main__":
    print(A2UI_SCHEMA)

