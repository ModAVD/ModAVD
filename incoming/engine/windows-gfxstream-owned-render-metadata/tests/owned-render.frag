#version 450
layout(push_constant) uniform Frame {
    float x, previousX, jitterX, jitterY;
    uint reset, foreground;
} pc;
layout(location=0) in vec2 currentPixel;
layout(location=1) in vec2 previousPixel;
layout(location=0) out vec4 preHud;
layout(location=1) out vec2 motion;
layout(location=2) out float valid;
layout(location=3) out float hudAlpha;
void main() {
    bool fg=pc.foreground!=0;
    // Sample a continuous, jitter-sensitive high-frequency signal at the
    // actual unjittered scene coordinate. The red channel remains the
    // existing fixture's foreground/background identity for host tests.
    float signal=fract(currentPixel.x*.25+currentPixel.y*.125);
    preHud=vec4(fg?.8:.1,signal,0,1);
    // Both varyings originate from the same surface's current/previous
    // geometry. No artificial velocity is inferred from final color.
    motion=pc.reset!=0?vec2(0):previousPixel-currentPixel;
    bool previouslyOccluded=(!fg && currentPixel.x>=pc.previousX &&
        currentPixel.x<pc.previousX+80 && currentPixel.y>=40 && currentPixel.y<120);
    valid=(pc.reset==0&&!previouslyOccluded)?1:0;
    hudAlpha=0;
}
