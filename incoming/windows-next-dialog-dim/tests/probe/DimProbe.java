package org.modavd.dimtest;

import android.app.Activity;
import android.app.Dialog;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.drawable.ColorDrawable;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.widget.TextView;

public final class DimProbe extends Activity {
    private Dialog dialog;
    private View content;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        content = new View(this);
        content.setBackgroundColor(Color.WHITE);
        setContentView(content);
        show(getIntent());
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        show(intent);
    }

    private void show(Intent intent) {
        if (dialog != null) dialog.dismiss();
        int dim = intent.getIntExtra("dim", 65);
        if (dim == -1) return;
        if (dim == -2) {
            requestPermissions(new String[]{android.Manifest.permission.POST_NOTIFICATIONS}, 7);
            return;
        }
        boolean translucent = dim == -3;
        dialog = new Dialog(this);
        dialog.requestWindowFeature(Window.FEATURE_NO_TITLE);
        TextView label = new TextView(this);
        label.setText(translucent ? "" : "Dim " + dim + "%");
        label.setTextSize(20);
        label.setTextColor(Color.WHITE);
        label.setGravity(Gravity.CENTER);
        label.setBackgroundColor(translucent ? 0x80000000 : Color.rgb(84, 92, 140));
        dialog.setContentView(label);
        Window window = dialog.getWindow();
        window.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
        if (translucent) {
            window.clearFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND);
        } else {
            window.addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND);
            window.setDimAmount(dim / 100f);
        }
        window.setElevation(0);
        dialog.show();
        window.setLayout(320, 180);
    }
}
