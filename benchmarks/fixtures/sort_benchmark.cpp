#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    int n;
    if (!(cin >> n)) return 0;
    vector<long long> values(n);
    for (int i = 0; i < n; ++i) cin >> values[i];
    sort(values.begin(), values.end());
    long long checksum = 0;
    for (int i = 0; i < n; ++i) checksum += values[i] * (i + 1LL);
    cout << checksum << "\n";
    return 0;
}
