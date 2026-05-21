import json
import pandas as pd
from colormath.color_objects import sRGBColor, LabColor
from colormath.color_conversions import convert_color
from colormath.color_diff import delta_e_cie2000
from acb import decode_acb, encode_acb

import numpy as np

# Искусственно возвращаем удаленный метод
if not hasattr(np, 'asscalar'):
    np.asscalar = lambda a: a.item()


# Reading from a file
with open('pantone-connect-book-cache.json', 'r') as f:
    rawdata = json.load(f)

dataC = pd.DataFrame(rawdata[0]["value"]["colors"])
dataU = pd.DataFrame(rawdata[1]["value"]["colors"])

dataC = dataC.drop(columns=['name','hex','lab','cmyk','recipes','cssColor','positionInBook','pageNumberInBook','book','hsl'])
dataU = dataU.drop(columns=['name','hex','lab','cmyk','recipes','cssColor','positionInBook','pageNumberInBook','book','hsl'])

dataC[['rgb_R','rgb_G','rgb_B']] = dataC['rgb'].apply(pd.Series)[['r', 'g', 'b']]
dataU[['rgb_R','rgb_G','rgb_B']] = dataU['rgb'].apply(pd.Series)[['r', 'g', 'b']]


def get_lab_coords(row):
    # Создаем цвет из каналов текущей строки
    srgb = sRGBColor(row['rgb_R'], row['rgb_G'], row['rgb_B'], is_upscaled=True)
    lab = convert_color(srgb, LabColor, target_illuminant='d50')
    # Возвращаем обычный список из трех чисел
    return [lab.lab_l, lab.lab_a, lab.lab_b]


dataC[['lab_l', 'lab_a', 'lab_b']] = dataC.apply(get_lab_coords, axis=1, result_type='expand')
dataU[['lab_l', 'lab_a', 'lab_b']] = dataU.apply(get_lab_coords, axis=1, result_type='expand')


with open("acb_sample/PANTONE Solid Coated-V4.acb", "rb") as f:
    book = decode_acb(f.read())

dataC_ref = dataC.copy()

#print(dataC_ref.head(10))
#print(book.colors)

def compare(row):
    name = row['code']
    found = next((color for color in book.colors if color.name == name), None)
    if(found):
        #print(f'search {row['code']} found {found.name}')
        lab_ref = LabColor(found.components[0], found.components[1], found.components[2], observer='2', illuminant='d50')
        lab_smp = LabColor(row['lab_l'], row['lab_a'], row['lab_b'], observer='2', illuminant='d50')
        de = [delta_e_cie2000(lab_ref, lab_smp, Kl=1, Kc=1, Kh=1)]
        #print(de, type(de))
        #print(found.components, type(found.components))

        val = found.components + de
        #print(val)
        return val
    else: print(name)


dataC_ref[['reflab_l', 'reflab_a', 'reflab_b', 'dE2000']] = dataC_ref.apply(compare, axis=1, result_type='expand')

print(dataC_ref.head(15), '\n'*2)

print(f'Mean deltaE2000: {dataC_ref['dE2000'].mean()}')
print(f'Median deltaE2000: {dataC_ref['dE2000'].median()}')
print(f'Min deltaE2000: {dataC_ref['dE2000'].min()} : code {dataC_ref.loc[dataC_ref['dE2000'].idxmin(), 'code']}')

print(f'Max deltaE2000: {dataC_ref['dE2000'].max()} : code {dataC_ref.loc[dataC_ref['dE2000'].idxmax(), 'code']}')
print(f'Largest deltaE2000: \n{dataC_ref.nlargest(10, 'dE2000')}')


print('\n'*2)

""" 
with open("acb_sample/PANTONE Solid Coated-V4.acb", "rb") as f:
    book = decode_acb(f.read())

for c in book.colors: print(c)
print(type(book))

with open("out/out.acb", "wb") as f:
    data: bytes = encode_acb(book)
    f.write(data)
 """
