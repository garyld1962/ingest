/** <summary>A generic type</summary> */
partial class C<T> { partial void M<U>(T first, U second); }
partial class C<V> { partial void M<W>(V renamed, W other) {} }
class Holder { public int Count; void M() { Count++; } public const string Label = "a_b"; }
enum State { Open, Closed }
