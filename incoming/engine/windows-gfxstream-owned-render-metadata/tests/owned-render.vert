#version 450
layout(push_constant) uniform Frame {
    float x, previousX, jitterX, jitterY;
    uint reset, foreground;
} pc;
layout(location=0) out vec2 currentPixel;
layout(location=1) out vec2 previousPixel;
const vec2 corners[6]=vec2[](vec2(0,0),vec2(1,0),vec2(1,1),
                           vec2(0,0),vec2(1,1),vec2(0,1));
void main() {
    vec2 corner=corners[gl_VertexIndex];
    float depth;
    if(pc.foreground!=0) {
        currentPixel=vec2(pc.x,40)+corner*80;
        previousPixel=vec2(pc.previousX,40)+corner*80;
        depth=.25;
    } else {
        currentPixel=vec2(-1)+corner*vec2(322,182);
        previousPixel=currentPixel;
        depth=1;
    }
    vec2 rasterPixel=currentPixel+vec2(pc.jitterX,pc.jitterY);
    gl_Position=vec4(rasterPixel/vec2(320,180)*2-1,depth,1);
}
