package org.modavd.frameprobe;

import android.app.Activity;
import android.graphics.Canvas;
import android.graphics.Color;
import android.os.Bundle;
import android.view.View;
import android.view.WindowManager;

public final class Probe extends Activity {
    private int tick;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        getWindow().getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY | View.SYSTEM_UI_FLAG_FULLSCREEN |
                View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_LAYOUT_STABLE |
                View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN);
        final boolean transitions = getIntent().getBooleanExtra("black", false);
        final int freeze = getIntent().getIntExtra("freeze", -1);
        setContentView(new View(this) {
            @Override protected void onDraw(Canvas canvas) {
                if (tick != freeze) ++tick;
                // Two base-200 digits and a check byte. Every pixel carries the same tick.
                int r = 32 + tick % 200;
                int g = 32 + tick / 200 % 200;
                int b = 32 + tick * 73 % 200;
                canvas.drawColor(transitions && tick % 180 >= 150 ?
                        Color.BLACK : Color.rgb(r, g, b));
                if (tick != freeze) postInvalidateOnAnimation();
            }
        });
    }
}
