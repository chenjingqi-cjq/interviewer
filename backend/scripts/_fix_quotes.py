import os, ast

parts_dir = r'D:\TRAE\teae\backend\scripts\parts'

files = [f for f in os.listdir(parts_dir) if f.endswith('.py')]

for pf in files:
    full = os.path.join(parts_dir, pf)
    
    # Check if it parses
    with open(full, encoding='utf-8') as f:
        content = f.read()
    
    try:
        ast.parse(content)
        print(f'  OK: {pf}')
    except SyntaxError as e:
        print(f'  FIXING {pf} - error at line {e.lineno}: {e.msg}')
        
        # Simple approach: replace any double-quote that is NOT a field delimiter
        # Field delimiters are: after "{", ",", ": " or before ", }"
        # A nested quote is one that appears inside a string value, between Chinese characters
        
        # More robust: replace pattern like ..."Chinese"... where the quote is inside a value
        # We'll replace all " that are preceded by a non-special char and followed by a non-special char
        # Special chars adjacent to legitimate field quotes: { : , } [ ] \n
        
        import re
        
        # Actually let's just replace all " inside strings with '
        # But we need to preserve the outer double quotes
        
        # Better approach: use regex to find all strings and replace internal quotes
        def fix_internal_quotes(s):
            # This regex matches a Python string value: "..." 
            # We need to find the "  that opens/closes strings and leave those alone
            # The problematic ones are additional " inside
            
            # Strategy: tokenize by legitimate boundaries
            # In our format: {"k": "v", "k": "v"}
            # Each value is a "..." between ": " and (", " or "})")
            
            # Simple fix: replace " with ' only when it appears between Chinese chars
            # Use a regex: (?<=[\u4e00-\u9fff])"(?=[\u4e00-\u9fff，。；！？：、（）《》])
            result = re.sub(r'(?<=[^\s:,\{\}\[\]\'"\(\)\u4e00-\u9fff])"(?=[^\s:,\{\}\[\]\'"\(\)\u4e00-\u9fff])', "'", s)
            return result
        
        new_content = fix_internal_quotes(content)
        
        # Verify fix worked
        try:
            ast.parse(new_content)
            with open(full, 'w', encoding='utf-8') as f:
                f.write(new_content)
            print(f'    Fixed successfully!')
        except SyntaxError as e2:
            print(f'    Still broken at line {e2.lineno}: {e2.msg}')
            # Show the problem line
            lines = new_content.split('\n')
            if e2.lineno <= len(lines):
                print(f'    Content: {lines[e2.lineno-1][:200]}')
