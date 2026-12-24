// Minimal projections of the public WebView2 Win32 COM interfaces.
// Unused methods preserve the SDK v1 interface order and are never called.
using System;
using System.Runtime.InteropServices;

[StructLayout(LayoutKind.Sequential)]
public struct Rect { public int left, top, right, bottom; }

[ComVisible(true), Guid("4E8A3389-C9D8-4BD2-B6B5-124FEE6CC14D"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface EnvironmentReady {
    [PreserveSig] int Invoke(int hr, BrowserEnvironment env);
}
[ComVisible(true), Guid("6C4819F3-C9B7-4260-8127-C9F5BDE7F68C"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface ControllerReady {
    [PreserveSig] int Invoke(int hr, BrowserController controller);
}
[ComVisible(true), Guid("9ADBE429-F36D-432B-9DDC-F8881FBD76E3"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface NavigationStarting {
    [PreserveSig] int Invoke(BrowserView sender, NavigationArgs args);
}
[ComImport, Guid("B96D755E-0319-4E92-A296-23436F46A1FC"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface BrowserEnvironment {
    void CreateCoreWebView2Controller(IntPtr window, ControllerReady handler);
}
[ComImport, Guid("4D00C0D1-9434-4EB6-8078-8697A560334F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface BrowserController {
    void GetVisible(out int value);
    void SetVisible(int value);
    void GetBounds(out Rect rect);
    void SetBounds(Rect rect);
    void GetZoom(); void SetZoom(); void AddZoom(); void RemoveZoom();
    void BoundsAndZoom();
    void MoveFocus(int reason);
    void AddMove(); void RemoveMove(); void AddGot(); void RemoveGot();
    void AddLost(); void RemoveLost(); void AddKey(); void RemoveKey();
    void GetParent(); void SetParent();
    void NotifyParentWindowPositionChanged();
    void Close();
    void GetCoreWebView2(out BrowserView view);
}
[ComImport, Guid("76ECEACB-0462-4D94-AC83-423A6793775E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface BrowserView {
    void GetSettings(out BrowserSettings settings);
    void GetSource();
    void Navigate([MarshalAs(UnmanagedType.LPWStr)] string url);
    void NavigateToString();
    void AddNavigationStarting(NavigationStarting handler, out long token);
    void RemoveNavigationStarting(long token);
    void AContent(); void RContent(); void ASource(); void RSource(); void AHistory(); void RHistory();
    void ACompleted(); void RCompleted(); void AFrameStart(); void RFrameStart(); void AFrameEnd(); void RFrameEnd();
    void ADialog(); void RDialog(); void APermission(); void RPermission(); void AFailure(); void RFailure();
    void AScript(); void RScript(); void Execute(); void Preview(); void Reload(); void SendJson(); void SendText();
    void AMessage(); void RMessage(); void Protocol(); void Pid(); void CanBack(); void CanForward();
    void Back(); void Forward(); void Receiver(); void Stop(); void AWindow(); void RWindow();
    void ATitle(); void RTitle(); void Title(); void AHost(); void RHost(); void Developer();
    void AFull(); void RFull(); void Full();
    void AddWebResourceRequested(ResourceHandler handler, out long token);
    void RemoveWebResourceRequested(long token);
    void AddWebResourceRequestedFilter([MarshalAs(UnmanagedType.LPWStr)] string uri, int context);
}
[ComImport, Guid("5B495469-E119-438A-9B18-7604F25F2E49"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface NavigationArgs {
    void GetUri([MarshalAs(UnmanagedType.LPWStr)] out string url);
    void GetUserInitiated(); void GetRedirected(); void GetHeaders(); void GetCancel();
    void SetCancel(int cancel);
}
[ComImport, Guid("E562E4F0-D7FA-43AC-8D71-C05150499F00"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface BrowserSettings {
    void GetScript(); void SetScript(int value);
    void GetMessaging(); void SetMessaging(int value);
    void GetDialogs(); void SetDialogs(int value);
    void GetStatus(); void SetStatus(int value);
    void GetDevTools(); void SetDevTools(int value);
    void GetMenus(); void SetMenus(int value);
    void GetHostObjects(); void SetHostObjects(int value);
    void GetZoom(); void SetZoom(int value);
    void GetErrorPage(); void SetErrorPage(int value);
}


[ComVisible(true), Guid("AB00B74C-15F1-4646-80E8-E76341D25D71"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface ResourceHandler {
    [PreserveSig] int Invoke(BrowserView sender, ResourceArgs args);
}
[ComImport, Guid("453E667F-12C7-49D4-BE6D-DDBE7956F57A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface ResourceArgs { void Request(out ResourceRequest request); }
[ComImport, Guid("97055CD4-512C-4264-8B5F-E3F446CEA6A5"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface ResourceRequest {
    void Uri([MarshalAs(UnmanagedType.LPWStr)] out string uri);
    void PutUri(); void Method(); void PutMethod(); void Content(); void PutContent();
    void Headers(out RequestHeaders headers);
}
[ComImport, Guid("E86CAC0E-5523-465C-B536-8FB9FC8C8C60"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface RequestHeaders {
    void Get(); void GetMany(); void Contains();
    void SetHeader([MarshalAs(UnmanagedType.LPWStr)] string name,[MarshalAs(UnmanagedType.LPWStr)] string value);
}
