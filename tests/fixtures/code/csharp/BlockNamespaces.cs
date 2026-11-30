namespace A {
    namespace B {
        interface I { void M(); }
        class C : I {
            void I.M() {}
            void M(ref int a) {}
            void M(int a) {}
        }
    }
}
namespace N {
    partial class C {
        partial void M(int x);
        void M(string x) {}
    }
    partial class C {
        partial void M(int renamed) {}
    }
}
