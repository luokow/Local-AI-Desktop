using System;
using System.Diagnostics.CodeAnalysis;
using System.IO;
using System.Runtime.InteropServices;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

// Read just the breadcrumb and file-list providers on an unregistered Explorer window.
// No cursor movement, focus change, keyboard simulation or dependency on a Python host.
internal static class ExplorerItemsView
{
    private const int Descendants = 4, Name = 30005, ClassName = 30012;
    private const int Selection = 10001, SelectionItem = 10010;

    [DynamicDependency(DynamicallyAccessedMemberTypes.All, typeof(IAutomation))]
    [DynamicDependency(DynamicallyAccessedMemberTypes.All, typeof(IElement))]
    [DynamicDependency(DynamicallyAccessedMemberTypes.All, typeof(IElements))]
    [DynamicDependency(DynamicallyAccessedMemberTypes.All, typeof(ISelection))]
    [DynamicDependency(DynamicallyAccessedMemberTypes.All, typeof(ISelectionItem))]
    public static bool TrySelect(nint window, string path, Func<bool> stillCurrent)
    {
        var type = Type.GetTypeFromCLSID(new Guid("ff48dba4-60ef-4201-aa87-54103eef594e"))!;
        var automation = (IAutomation)Activator.CreateInstance(type)!;
        var root = automation.ElementFromHandle(window);
        IElements Find(IElement parent, int property, string value) =>
            parent.FindAll(Descendants, automation.CreatePropertyCondition(property, value));
        bool IsTargetFolder()
        {
            var crumbs = Find(root, ClassName, "FileExplorerExtensions.BreadcrumbBarItemControl");
            var names = new string[crumbs.Length()];
            for (int i = 0; i < names.Length; i++)
                names[i] = (string)crumbs.GetElement(i).GetCurrentPropertyValue(Name);
            return WindowsFileReveal.MatchesFolder(Path.GetDirectoryName(path)!, names);
        }

        if (!IsTargetFolder()) return false;
        var views = Find(root, ClassName, "UIItemsView");
        if (views.Length() != 1) return false;
        var list = views.GetElement(0);
        if (list.GetCurrentPattern(Selection) is not ISelection selection) return false;
        if (selection.GetCurrentSelection().Length() != 0) return true;
        var name = Path.GetFileName(path);
        var matches = Find(list, Name, name);
        if (matches.Length() == 0 && Path.HasExtension(name))
        {
            name = Path.GetFileNameWithoutExtension(name);
            matches = Find(list, Name, name);
        }
        if (matches.Length() != 1 || !WindowsFileReveal.MatchesDisplayName(path, name)) return false;
        var item = matches.GetElement(0);
        if (item.GetCurrentPropertyValue(ClassName) as string != "UIItem"
            || item.GetCurrentPattern(SelectionItem) is not ISelectionItem target) return false;
        if (!IsTargetFolder() || selection.GetCurrentSelection().Length() != 0 || !stillCurrent()) return true;
        target.Select();
        return true;
    }

    // IUnknown interfaces from UIAutomationClient.h. Gaps skip unused SDK methods.
    [ComImport, Guid("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IAutomation
    {
        void _VtblGap1_3();
        IElement ElementFromHandle(nint hwnd);
        void _VtblGap2_16();
        [return: MarshalAs(UnmanagedType.IUnknown)]
        object CreatePropertyCondition(int id, [MarshalAs(UnmanagedType.Struct)] object value);
    }

    [ComImport, Guid("d22108aa-8ac5-49a5-837b-37bbb3d7591e"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IElement
    {
        void _VtblGap1_3();
        IElements FindAll(int scope, [MarshalAs(UnmanagedType.IUnknown)] object condition);
        void _VtblGap2_3();
        [return: MarshalAs(UnmanagedType.Struct)] object GetCurrentPropertyValue(int id);
        void _VtblGap3_5();
        [return: MarshalAs(UnmanagedType.IUnknown)] object GetCurrentPattern(int id);
    }

    [ComImport, Guid("14314595-b4bc-4055-95f2-58f2e42c9855"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IElements
    {
        int Length();
        IElement GetElement(int index);
    }

    [ComImport, Guid("5ed5202e-b2ac-47a6-b638-4b0bf140d78e"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface ISelection { IElements GetCurrentSelection(); }

    [ComImport, Guid("a8efa66a-0fda-421a-9194-38021f3578ea"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface ISelectionItem { void Select(); }
}
