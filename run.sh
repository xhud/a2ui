#!/bin/bash
# A2UI v2 启动脚本

echo "🚀 启动 A2UI v2 服务..."
echo ""

# 检查 Python 环境
if ! command -v python3 &> /dev/null; then
    echo "❌ 未找到 Python3，请先安装"
    exit 1
fi

# 进入项目目录
cd "$(dirname "$0")"

# 检查依赖
echo "📦 检查依赖..."
pip3 install -q -r requirements.txt

# 启动服务
echo ""
echo "🎁 A2UI v2 服务启动中..."
echo "   访问地址: http://localhost:8001"
echo ""

python3 main.py

