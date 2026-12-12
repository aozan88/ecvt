// Fixture for the a02 test-link eval (M8-T8): xUnit tests against the wallet API.
using System.Net.Http;
using System.Net.Http.Json;
using Xunit;

public class WalletApiTests
{
    private readonly HttpClient _client = new HttpClient();

    [Fact]
    public async Task Transfer_moves_money()
    {
        var r = await _client.PostAsJsonAsync("/transfers", new { from_account = 1, to_account = 2, amount = 5 });
        Assert.True(r.IsSuccessStatusCode);
    }

    [Theory]
    [InlineData(1)]
    public async Task History_is_readable(int id)
    {
        var r = await _client.GetAsync($"/accounts/{id}/transactions");
        Assert.True(r.IsSuccessStatusCode);
    }

    [Fact]
    public async Task Admin_reset_is_closed()
    {
        var msg = new HttpRequestMessage(HttpMethod.Post, "/admin/reset");
        var r = await _client.SendAsync(msg);
        Assert.False(r.IsSuccessStatusCode);
    }

    private async Task<int> CreateAccount() => 1;
}
