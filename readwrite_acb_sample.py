from acb import decode_acb, encode_acb


with open("acb_sample/PANTONE Solid Coated-V4.acb", "rb") as f:
    book = decode_acb(f.read())

for c in book.colors: print(c)
print(type(book))

with open("out/out.acb", "wb") as f:
    data: bytes = encode_acb(book)
    f.write(data)