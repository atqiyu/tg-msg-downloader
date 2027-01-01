# JavaScript bridge methods are invoked by name from the WebUI.
-keepclassmembers class com.atqiyu.tgmsg.NativeBridge {
    @android.webkit.JavascriptInterface <methods>;
}
