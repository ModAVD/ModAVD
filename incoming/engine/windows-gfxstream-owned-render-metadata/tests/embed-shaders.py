from pathlib import Path
import struct
out="#pragma once\n#include <cstdint>\n"
for name,f in [('kOwnedVert','owned-render.vert.spv'),('kOwnedFrag','owned-render.frag.spv')]:
 b=Path(f).read_bytes()
 words=struct.unpack('<%dI'%(len(b)//4),b)
 out+="inline constexpr uint32_t "+name+"[]={\n"
 for i in range(0,len(words),8):out+='  '+','.join('0x%08xu'%v for v in words[i:i+8])+',\n'
 out+='};\n'
Path('owned-render-shaders.h').write_text(out)
