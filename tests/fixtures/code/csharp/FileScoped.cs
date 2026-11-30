using System;
namespace Acme;
/// <summary>Café</summary>
[Serializable]
public partial class Box<T> {
    /// <summary>Construct</summary>
    public Box(int count) {}
    static Box() {}
    public string Name { get; set; }
    public T Echo(T value) => value;
    public static Box<T> operator +(Box<T> a, Box<T> b) => a;
    public static implicit operator int(Box<T> b) => 0;
    class Nested { public void Run() {} }
}
