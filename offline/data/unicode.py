import re
import sys

def convert_unicode_to_chinese(file_path):
    """
    将 JS 文件中的 Unicode 转义序列（如 \\u4F60）转换为中文字符
    :param file_path: JS 文件路径
    """
    try:
        # 读取文件内容（UTF-8 编码）
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()
        
        # 正则匹配替换所有 Unicode 转义序列
        converted_content = re.sub(
            r'\\u([0-9a-fA-F]{4})', 
            lambda m: chr(int(m.group(1), 16)), 
            content
        )
        
        # 写回原文件（可选：可改为输出到新文件）
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(converted_content)
            
        print(f"✅ 转换成功: {file_path}")
    
    except Exception as e:
        print(f"❌ 转换失败: {str(e)}")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("请拖拽 JS 文件到本脚本")
        sys.exit(1)
    
    for file_path in sys.argv[1:]:
        convert_unicode_to_chinese(file_path)
