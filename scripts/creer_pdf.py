import os

pdf_content = b'''%PDF-1.1
%\xe2\xe3\xcf\xd3
1 0 obj
<< /Type /Catalog /Pages 2 0 R >>
endobj
2 0 obj
<< /Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 595 842] >>
endobj
3 0 obj
<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> /Contents 4 0 R >>
endobj
4 0 obj
<< /Length 47 >>
stream
BT
/F1 36 Tf
100 700 Td
(Bonjour) Tj
ET
endstream
endobj
xref
0 5
0000000000 65535 f 
0000000015 00000 n 
0000000065 00000 n 
0000000147 00000 n 
0000000295 00000 n 
trailer
<< /Root 1 0 R /Size 5 >>
startxref
394
%%EOF
'''

file_path = os.path.join(os.path.dirname(__file__), '..', 'bonjour.pdf')
with open(file_path, 'wb') as f:
    f.write(pdf_content)

print(f"Fichier PDF créé avec succès : {os.path.abspath(file_path)}")
