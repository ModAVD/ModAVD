// Copyright 2026 jinghero
// SPDX-License-Identifier: Apache-2.0
package org.modavd.test.rotation;

import android.app.Activity;
import android.content.Intent;
import android.content.res.Configuration;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.os.Bundle;
import android.util.Log;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;

/** A stationary, asymmetric screen. Each corner and each contact can be identified independently. */
public class RotationProbe extends Activity {
    public static final class Wide extends RotationProbe {}
    public static final class SensorWide extends RotationProbe {}
    public static final class Tall extends RotationProbe {}
    public static final class Full extends RotationProbe {}
    public static final class ReverseWide extends RotationProbe {}
    public static final class ReverseTall extends RotationProbe {}
    public static final class Mutable extends RotationProbe {
        private void turn(Intent intent) {
            int orientation = intent.getIntExtra("turn", -1);
            if (orientation >= 0)
                setRequestedOrientation(orientation);
        }
        @Override
        public void onCreate(Bundle state) {
            super.onCreate(state);
            turn(getIntent());
        }
        @Override
        public void onNewIntent(Intent intent) {
            super.onNewIntent(intent);
            turn(intent);
        }
    }

    private int sequence, taps;
    private boolean animate;
    private Pattern pattern;
    private void hideBars() {
        WindowInsetsController insets = getWindow().getInsetsController();
        if (insets != null) {
            insets.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            insets.hide(WindowInsets.Type.systemBars());
        }
    }
    @Override
    public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        getWindow().setDecorFitsSystemWindows(false);
        animate = getIntent().getBooleanExtra("animate", false);
        pattern = new Pattern();
        setContentView(pattern);
        hideBars();
    }
    @Override
    public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused)
            hideBars();
    }
    @Override
    public void onConfigurationChanged(Configuration config) {
        super.onConfigurationChanged(config);
        if (pattern != null)
            pattern.invalidate();
    }
    private final class Pattern extends View {
        final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        final int[] inks = {0xff3a99ff, 0xffffaa35, 0xff27ceaa, 0xffb18bff};
        final String[] captions = {"1", "2", "3", "4"};
        int lastX = -1, lastY = -1;
        Pattern() {
            super(RotationProbe.this);
            paint.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
            paint.setTextAlign(Paint.Align.CENTER);
        }
        @Override
        public void onDraw(Canvas c) {
            final int w = getWidth(), h = getHeight(), rotation = getDisplay().getRotation();
            final float u = Math.min(w, h) / 720f;
            c.drawColor(0xff101925);
            paint.setStyle(Paint.Style.FILL);
            paint.setColor(0xff253646);
            for (int i = 1; i < 10; i++) {
                c.drawRect(w * i / 10f, 0, w * i / 10f + u, h, paint);
                c.drawRect(0, h * i / 10f, w, h * i / 10f + u, paint);
            }
            for (int i = 0; i < 4; i++) {
                float x = (i % 2 == 0 ? .13f : .87f) * w, y = (i < 2 ? .16f : .84f) * h;
                paint.setColor(inks[i]);
                c.drawRoundRect(x - u * 56, y - u * 56, x + u * 56, y + u * 56, u * 20, u * 20, paint);
                paint.setColor(0xff101925);
                paint.setTextSize(52 * u);
                c.drawText(captions[i], x, y + 18 * u, paint);
            }
            paint.setColor(0xff89a6c0);
            paint.setTextSize(24 * u);
            c.drawText("TOP", w * .5f, h * .105f, paint);
            paint.setColor(Color.WHITE);
            paint.setTextSize(52 * u);
            c.drawText(RotationProbe.this.getClass().getSimpleName(), w * .5f, h * .47f, paint);
            paint.setTextSize(30 * u);
            c.drawText(w + "  ×  " + h + "     /     " + rotation * 90 + "°", w * .5f,
                h * .47f + 54 * u, paint);
            paint.setTextSize(23 * u);
            paint.setColor(0xff89a6c0);
            c.drawText(
                "Frame " + (++sequence) + (lastX < 0 ? "" : "     ·     Touch " + lastX + ", " + lastY),
                w * .5f, h * .47f + 105 * u, paint);
            if (lastX >= 0) {
                paint.setStyle(Paint.Style.STROKE);
                paint.setStrokeWidth(5 * u);
                paint.setColor(Color.WHITE);
                c.drawCircle(lastX, lastY, 34 * u, paint);
            }
            if (animate) {
                paint.setStyle(Paint.Style.FILL);
                paint.setColor((taps & 1) == 0 ? 0xff101010 : 0xfff0f0f0);
                c.drawRect(
                    w * .5f - 36 * u, h * .5f - 36 * u, w * .5f + 36 * u, h * .5f + 36 * u, paint);
                // Binary bar in the middle third, one sample per vsync.
                float x = w * .25f;
                for (int j = 0; j < 10; j++) {
                    paint.setColor((sequence & (1 << j)) == 0 ? 0xff101010 : 0xfff0f0f0);
                    c.drawRect(x, h * .2f, x + w * .05f, h * .26f, paint);
                    x += w * .05f;
                }
                if ((sequence % 60) == 0)
                    Log.i("Rotation847",
                        "tick=" + sequence + " t=" + android.os.SystemClock.elapsedRealtimeNanos());
                postInvalidateOnAnimation();
                return;
            }
            Log.i("Rotation847",
                "frame=" + sequence + " mode=" + RotationProbe.this.getClass().getSimpleName()
                    + " display=" + w + "x" + h + " rotation=" + rotation);
        }
        @Override
        public boolean onTouchEvent(MotionEvent e) {
            if (e.getActionMasked() == MotionEvent.ACTION_DOWN)
                taps++;
            int i = e.getActionIndex();
            lastX = Math.round(e.getX(i));
            lastY = Math.round(e.getY(i));
            Log.i("Rotation847",
                "event=" + e.getActionMasked() + " x=" + lastX + " y=" + lastY
                    + " rawX=" + Math.round(e.getRawX(i)) + " rawY=" + Math.round(e.getRawY(i))
                    + " id=" + e.getPointerId(i) + " count=" + e.getPointerCount()
                    + " display=" + getWidth() + "x" + getHeight()
                    + " rotation=" + getDisplay().getRotation() + " frame=" + sequence);
            invalidate();
            return true;
        }
    }
}
