package com.tulipagent.app;

import android.os.Bundle;
import android.webkit.WebView;

import androidx.activity.OnBackPressedCallback;

import com.getcapacitor.Bridge;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        // 接管系统返回键（含全面屏手势返回）：
        // 1. 先交给 Web（关闭弹窗 / 逐级返回页面）；
        // 2. Web 未处理时走 WebView 历史后退（例如 /admin → 首页）；
        // 3. 都没有时退到后台而不是直接销毁，重新打开可继续之前的页面。
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                handleWebBack();
            }
        });
    }

    private void handleWebBack() {
        Bridge bridge = getBridge();
        WebView webView = bridge != null ? bridge.getWebView() : null;
        if (webView == null) {
            moveTaskToBack(true);
            return;
        }

        webView.evaluateJavascript(
            "(function(){try{return !!(window.__tulipHandleBack && window.__tulipHandleBack());}catch(e){return false;}})()",
            handled -> {
                if ("true".equals(handled)) {
                    return;
                }
                if (webView.canGoBack()) {
                    webView.goBack();
                } else {
                    moveTaskToBack(true);
                }
            }
        );
    }
}
