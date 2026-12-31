// What step 10 adds: comparisons, && || !, ?:, if, while, for, do-while, break, continue.
class Loops {
  static int fib(int n) {
    if (n < 2) return n;
    return fib(n - 1) + fib(n - 2);
  }
  static int gcd(int a, int b) {
    while (b != 0) { int t = a % b; a = b; b = t; }
    return a;
  }
  static boolean isPrime(int n) {
    if (n < 2) return false;
    for (int d = 2; d * d <= n; d++) if (n % d == 0) return false;
    return true;
  }
  static int max(int a, int b) { return a > b ? a : b; }

  public static void main(String[] args) {
    System.out.println(fib(20));
    System.out.println(gcd(1071, 462));
    int count = 0;
    for (int i = 0; i < 100; i++) {
      if (!isPrime(i)) continue;
      count++;
      if (count == 10 || i > 50 && i < 60) { System.out.println(i); }
    }
    System.out.println(count);
    int n = 27;
    int steps = 0;
    do {
      if (n % 2 == 0) n = n / 2; else n = 3 * n + 1;
      steps++;
      if (steps >= 1000) break;
    } while (n != 1);
    System.out.println(steps);
    System.out.println(max(3, 9));
    boolean both = count > 20 && steps > 100;
    System.out.println(both);
  }
}
