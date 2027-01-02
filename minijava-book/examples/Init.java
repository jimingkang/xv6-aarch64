class Log {
  static int say(String s, int v) {
    System.out.println(s);
    return v;
  }
}
class Base {
  static int value = Log.say("Base init", 123);
}
class Derived extends Base {
  static int mark = Log.say("Derived init", 0);
}
class Elem {
  static int mark = Log.say("Elem init", 0);
}
class Konst {
  static final String HELLO = "hello";
  static int mark = Log.say("Konst init", 0);
}
class Init {
  public static void main(String[] args) {
    System.out.println(Derived.value);
    Elem[] a = new Elem[10];
    System.out.println(a.length);
    System.out.println(Konst.HELLO);
  }
}
